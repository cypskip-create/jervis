//+------------------------------------------------------------------+
//| Jervis Dedicated NASDAQ-100 EA (Institutional v3.10)             |
//| Works with ANY MT5 broker (auto-discovers NAS100/USTEC/US100/etc)|
//| Strategy: Institutional Multi-Horizon Triple-Engine (D1 / H1)    |
//|   Engine A (CRABEL):   Post-IB NY Vol Breakout (+/-0.60*D1ATR,   |
//|                        11:00-14:55 ET, 0.45*D1ATR SL -> EOD Exit)|
//|   Engine B (CONNORS):  D1 RSI(2)<15 or IBS<0.20 Bull Dip-Buy     |
//|                        (D1>EMA200 & Close<EMA5 -> Exit > EMA5)   |
//|   Engine C (DONCHIAN): Post-IB H1 Donchian(20) + D1 EMA20/50 +   |
//|                        Weekly Open (11:00-15:55 ET -> 2.5R TP)   |
//| Controls: Full Live Web Dashboard Bridge (jervis_control.cfg +   |
//|           jervis_trade_reasons.log) + USD News & D1-ATR Shock    |
//+------------------------------------------------------------------+
#property copyright "Jervis Trading Systems"
#property version   "3.17"
#property strict
#property description "Institutional NASDAQ-100 EA v3.17: Post-IB Crabel, Connors D1 Dip-Buy, H1 Donchian with Grade-Scaled Risk (B=0.25%, A=0.50%, A+=1.00%), Wicky-Close Downgrade, Price-Drift Guard & ECN Safety."

#include <Trade\Trade.mqh>

//--- 1. Broker & Account Settings
input group "=== 1. Broker & Account (Works With Any MT5 Broker) ==="
input string InpBrokerSymbolOverride  = "";       // Leave BLANK to auto-discover NAS100/USTEC/US100/NDX100
input bool   InpAutoTrade             = true;     // Enable automated entries & trade management
input bool   InpAllowLiveTrading      = false;    // Allow LIVE accounts (false = Demo-only safety lock)
input string InpServerFilter          = "";       // Optional broker server substring (blank = ANY broker)
input int    InpScanSeconds           = 5;        // Management & scan interval (seconds)
input ulong  InpMagic                 = 26092903; // Unique Magic Number (preserved for dashboard continuity)
input int    InpMaxSlippagePoints     = 50;       // Max order deviation in broker points
input int    InpMaxBarAgeSeconds      = 1800;     // Max seconds into new H1 bar allowed for fresh entry (1800s=30m; paired with Price-Drift guard)
input double InpMaxEntryChaseR        = 0.25;     // Max adverse price drift past H1 close in R (0.25R; pullbacks always allowed!)
input bool   InpEnableControlBridge   = true;     // Respect live pause & engine toggles from Jervis Web Dashboard
input int    InpTesterGmtOffsetHours  = 0;        // Strategy Tester only: broker server GMT offset (hours)

//--- 2. Risk & Portfolio Guardrails
input group "=== 2. Risk & Portfolio Limits ==="
input double InpRiskPercent           = 0.50;     // Base risk per trade (% of equity; used when grade scaling off or as dashboard throttle reference)
input bool   InpEnableGradeRiskScale  = true;     // Scale risk % by setup grade (B=0.25%, A=0.50%, A+=1.00%)
input double InpRiskGradeB            = 0.25;     // Risk % for Grade B setups
input double InpRiskGradeA            = 0.50;     // Risk % for Grade A setups
input double InpRiskGradeAPlus        = 1.00;     // Risk % for Grade A+ setups
input int    InpMaxOpenPositions      = 2;        // Max simultaneous NASDAQ positions (max 1 per engine)
input int    InpMaxLossesPerDay       = 2;        // Daily losing-trade lockout (0 = off)
input double InpMaxDailyLossPercent   = 2.0;      // Daily realized loss stop (% of balance)
input double InpMaxWeeklyLossPercent  = 5.0;      // Weekly realized loss stop (% of balance)
input double InpMaxDrawdownPercent    = 15.0;     // Peak equity drawdown stop (% — safe for 0.5%-1.0% risk)
input double InpMaxSpreadIndexPts     = 5.0;      // Max spread in index points (e.g. 5.00 on NAS100)
input double InpMinSLIndexPts         = 40.0;     // Min SL floor in index points

//--- 3. Engine A: Toby Crabel / Larry Williams Post-IB NY Volatility Breakout (Intraday -> EOD)
input group "=== 3. Engine A: Crabel Post-IB NY Breakout (11:00-14:55 ET) ==="
input bool   InpEnableCrabel          = true;     // Enable Engine A (Post-IB NY Open +/- k*D1_ATR -> 15:50 ET EOD)
input int    InpCrabelStartHourET     = 11;       // Start hour ET (11 = skips 09:30-10:59 opening-bell stop-hunt!)
input double InpCrabelAtrMult         = 0.60;     // NY Open breakout threshold (fraction of D1 ATR(14); plateau 0.56-0.64)
input double InpCrabelSlD1AtrMult     = 0.45;     // Stop Loss (D1 ATR(14) multiple — immune to overnight H1 ATR shrinkage!)
input double InpCrabelTargetRR        = 2.50;     // Hard Take Profit R:R cap (otherwise exits 15:50 ET EOD)
input bool   InpCrabelSkipFriday      = true;     // Skip Fridays (proven Mon-Thu institutional edge)

//--- 4. Engine B: Connors D1 RSI(2) / IBS Bull Dip-Buy Bounce (Swing)
input group "=== 4. Engine B: Connors D1 Dip-Buy Bounce ==="
input bool   InpEnableConnors         = true;     // Enable Engine B (D1>EMA200 & Close<EMA5 dip-buy -> Exit >EMA5)
input bool   InpConnorsReqBelowEma5   = true;     // Require closed D1 below D1 EMA(5) (prevents premature scratches)
input double InpConnorsRsi2Max        = 15.0;     // D1 RSI(2) oversold trigger (<15)
input double InpConnorsIbsMax         = 0.20;     // D1 Internal Bar Strength trigger (<0.20)
input double InpConnorsSlD1AtrMult    = 2.00;     // Catastrophe SL (D1 ATR(14) multiple)
input int    InpConnorsMaxHoldDays    = 8;        // Max holding trading days if EMA5 bounce hasn't triggered

//--- 5. Engine C: H1 Institutional Donchian(20) Post-IB Breakout (Swing)
input group "=== 5. Engine C: H1 Donchian(20) Post-IB Breakout (11:00-15:55 ET) ==="
input bool   InpEnableDonchian        = true;     // Enable Engine C (Post-IB H1 Donchian(20) + D1 EMA20/50 + Weekly Open)
input int    InpDonchianStartHourET   = 11;       // Start hour ET (11 = skips 10:00 ET opening-bell fakeout PF 0.39!)
input int    InpDonchianPeriod        = 20;       // H1 Donchian lookback bars (plateau 18-24)
input double InpDonchianSlH1AtrMult   = 2.00;     // Initial SL (H1 ATR(14) multiple)
input double InpDonchianTargetRR      = 2.50;     // Hard Take Profit R:R (2.50R pure proven 3Y PF 2.04!)
input int    InpDonchianMaxHoldHours  = 72;       // Max holding trading H1 bars
input bool   InpDonchianSkipFriday    = true;     // Skip Friday Donchian breakouts
input bool   InpDonchianUseSynthBE    = false;    // Optional: Synthetic Risk-Free BE (+1.15R: 25% / -0.28R SL)

//--- 6. USD High-Impact News & Flash-Shock Protection
input group "=== 6. USD News & Flash-Shock Protection ==="
input bool   InpEnableNewsGuard       = true;     // Use MT5 Native Economic Calendar (USD High-Impact)
input int    InpNewsBlockBeforeMin    = 30;       // Block new entries N min before USD High-Impact news
input int    InpNewsExitBeforeMin     = 15;       // Exit intraday Crabel trades N min before USD High-Impact news
input int    InpNewsBlockAfterMin     = 20;       // Stay flat N min after USD High-Impact news
input bool   InpEnableShockExit       = true;     // Emergency exit on extreme adverse flash-volatility spike

//--- Engine IDs
#define ENG_CRABEL   1
#define ENG_CONNORS  2
#define ENG_DONCHIAN 3

struct UsdNewsEvent
  {
   datetime event_time;
   string   title;
  };

CTrade       g_trade;
string       g_symbol              = "";
int          g_d1_ema5             = INVALID_HANDLE;
int          g_d1_ema20            = INVALID_HANDLE;
int          g_d1_ema50            = INVALID_HANDLE;
int          g_d1_ema200           = INVALID_HANDLE;
int          g_d1_rsi2             = INVALID_HANDLE;
int          g_d1_atr              = INVALID_HANDLE;
int          g_h1_atr              = INVALID_HANDLE;

datetime     g_last_h1_bar         = 0;
datetime     g_last_d1_bar         = 0;
int          g_crabel_traded_day   = 0;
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

//--- Live Dashboard Control Bridge State
bool         g_ctrl_master_on          = true;
bool         g_ctrl_shadow_mode        = false;
bool         g_ctrl_pair_on            = true;
bool         g_ctrl_crabel_on          = true;
bool         g_ctrl_connors_on         = true;
bool         g_ctrl_donchian_on        = true;
bool         g_ctrl_file_active        = false;
int          g_ctrl_config_version     = 0;
string       g_ctrl_global_mode        = "RUNNING";
bool         g_ctrl_emergency_flatten  = false;
double       g_ctrl_effective_risk_pct = -1.0;
int          g_ctrl_max_open           = -1;
int          g_ctrl_max_daily          = -1;
string       g_ctrl_blocked_ccy        = "";
string       g_ctrl_news_blackout      = "";
string       g_ctrl_news_exit          = "";
ulong        g_last_ctrl_ms            = 0;
ulong        g_last_hb_ms              = 0;
string       g_crabel_day_key          = "";
int          g_cached_srv_offset_sec   = 0;
bool         g_cached_srv_offset_ready = false;
bool         g_last_entry_transient    = false;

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

bool CsvListMatchesUsdOrIndex(const string csv_ccy)
  {
   if(csv_ccy == "") return false;
   string parts[];
   int cnt = StringSplit(csv_ccy, ',', parts);
   for(int i = 0; i < cnt; i++)
     {
      string tok = parts[i];
      StringTrimLeft(tok);
      StringTrimRight(tok);
      StringToUpper(tok);
      if(tok == "ALL" || tok == "USD" || tok == "NAS100" || tok == "USTEC" || tok == "NDX")
         return true;
     }
   return false;
  }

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
      PrintFormat("Jervis NASDAQ v3: configured override '%s' unavailable.", InpBrokerSymbolOverride);
      return "";
     }

   string aliases[13] =
     {
      "NAS100", "USTEC", "US100", "US100CASH", "NAS100CASH",
      "USTECH", "USTECH100", "NDX100", "NDX", "USA100",
      "NQ100", "TECH100", "NASDAQ"
     };

   for(int a = 0; a < 13; a++)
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
   g_ctrl_file_active        = true;
   bool allow_new            = true;
   bool bot_on               = true;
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
      else if(key == "BOT.nasdaq_core.ENABLED" || key == "nasdaq_enabled")
         bot_on = is_on;
      else if(key == "BOT.nasdaq_core.SHADOW_MODE")
         g_ctrl_shadow_mode = is_on;
      else if(key == "BOT.nasdaq_core.EFFECTIVE_RISK_PCT")
         g_ctrl_effective_risk_pct = StringToDouble(val);
      else if(key == "BOT.nasdaq_core.MAX_OPEN")
         g_ctrl_max_open = (int)StringToInteger(val);
      else if(key == "BOT.nasdaq_core.MAX_DAILY")
         g_ctrl_max_daily = (int)StringToInteger(val);
      else if(key == "BOT.nasdaq_core.SYM.NAS100" || key == "pair_NAS100" || key == "pair_USTEC" || key == "pair_US100")
         g_ctrl_pair_on = is_on;
      else if(key == "BOT.nasdaq_core.ENG.crabel" || key == "nasdaq_engine_crabel" || key == "nasdaq_engine_orb")
         g_ctrl_crabel_on = is_on;
      else if(key == "BOT.nasdaq_core.ENG.connors" || key == "nasdaq_engine_connors" || key == "nasdaq_engine_vwap_pullback")
         g_ctrl_connors_on = is_on;
      else if(key == "BOT.nasdaq_core.ENG.donchian" || key == "nasdaq_engine_donchian" || key == "nasdaq_engine_premarket")
         g_ctrl_donchian_on = is_on;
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
      else st_str = (g_ctrl_master_on && g_ctrl_pair_on) ? "ACTIVE" : "PAUSED";
     }
   double eff_risk = (g_ctrl_file_active && g_ctrl_effective_risk_pct >= 0.0)
                     ? MathMin(g_ctrl_effective_risk_pct, InpRiskPercent * 1.5)
                     : InpRiskPercent;
   string msg = (override_note != "")
                ? override_note
                : StringFormat("NAS100 | Open:%d | %s", open_cnt, g_status);

   string json = StringFormat(
      "{\"bot_id\":\"nasdaq_core\",\"version\":\"3.17\",\"asset_class\":\"indices\","
      "\"status\":\"%s\",\"mode\":\"%s\",\"broker_connected\":%s,\"algo_trading_enabled\":%s,"
      "\"open_positions\":%d,\"ack_config_version\":%d,\"effective_risk_pct\":%.4f,"
      "\"last_message\":\"%s\",\"timestamp\":\"%s\"}",
      JsonEscape(st_str), JsonEscape(g_ctrl_global_mode),
      connected ? "true" : "false", algo_on ? "true" : "false",
      open_cnt, g_ctrl_config_version, eff_risk,
      JsonEscape(msg), ts_iso
   );
   string tmp_path = "jervis_os\\heartbeats\\nasdaq_core.json.tmp";
   string dst_path = "jervis_os\\heartbeats\\nasdaq_core.json";
   int fh = FileOpen(tmp_path, FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(fh == INVALID_HANDLE)
      return;
   FileWriteString(fh, json);
   FileClose(fh);
   FileMove(tmp_path, FILE_COMMON, dst_path, FILE_COMMON | FILE_REWRITE);
  }

void LogNqTradeReasonToBridge(const ulong ticket, const string grade, const string reason)
  {
   if(ticket == 0 || MQLInfoInteger(MQL_TESTER))
      return;
   int fh = FileOpen("jervis_trade_reasons.log",
                     FILE_READ | FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_ANSI | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(fh == INVALID_HANDLE)
      return;
   FileSeek(fh, 0, SEEK_END);
   FileWriteString(fh, StringFormat("%I64u\t%s\t%s\t%s\n", ticket, grade, grade, reason));
   FileClose(fh);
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
   dst_start.year = tm.year; dst_start.mon = 3;  dst_start.day = NthSundayOfMonth(tm.year, 3, 2);
   dst_start.hour = 7; dst_start.min = 0; dst_start.sec = 0;
   dst_end.year   = tm.year; dst_end.mon   = 11; dst_end.day   = NthSundayOfMonth(tm.year, 11, 1);
   dst_end.hour   = 6; dst_end.min   = 0; dst_end.sec   = 0;
   return (gmt_ts >= StructToTime(dst_start) && gmt_ts < StructToTime(dst_end));
  }

datetime CurrentUTC()
  {
   if(MQLInfoInteger(MQL_TESTER))
      return BrokerNow() - InpTesterGmtOffsetHours * 3600;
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

datetime ServerBarToNewYork(const datetime bar_server_time)
  {
   return GmtToNewYork(bar_server_time - ServerToGmtOffsetSeconds());
  }

int NyDateKey(const datetime ny_ts)
  {
   MqlDateTime tm;
   TimeToStruct(ny_ts, tm);
   return tm.year * 10000 + tm.mon * 100 + tm.day;
  }

datetime StartOfNyDayServerTime(const datetime ny_now)
  {
   MqlDateTime tm;
   TimeToStruct(ny_now, tm);
   tm.hour = 0; tm.min = 0; tm.sec = 0;
   datetime ny_midnight = StructToTime(tm);
   int ny_offset_sec = IsUSEasternDST(CurrentUTC()) ? (-4 * 3600) : (-5 * 3600);
   return (ny_midnight - ny_offset_sec) + ServerToGmtOffsetSeconds();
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
         Print("Jervis NASDAQ WARNING: Another active JervisNasdaqEA chart is running! Keep on ONE chart only.");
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
//| Native MT5 Economic Calendar (USD High-Impact Events)            |
//+------------------------------------------------------------------+
void RefreshUsdCalendar()
  {
   if(!InpEnableNewsGuard) { g_news_banner = "OFF"; return; }
   if(MQLInfoInteger(MQL_TESTER)) { g_news_banner = "TESTER (calendar skipped)"; return; }
   datetime now_cal = CalendarNow();
   if(g_last_news_refresh > 0 && (now_cal - g_last_news_refresh) < 60) return;

   MqlCalendarValue values[];
   int count = CalendarValueHistory(values, now_cal - 86400, now_cal + 86400, NULL, "USD");
   if(count < 0)
     {
      g_last_news_refresh = now_cal - 50;
      if(ArraySize(g_usd_news) == 0) g_news_banner = "Calendar syncing...";
      return;
     }
   g_last_news_refresh = now_cal;
   ArrayResize(g_usd_news, 0);
   if(count == 0) { g_news_banner = "Active (0 USD High-Impact +/-24h)"; return; }

   int stored = 0;
   for(int i = 0; i < count; i++)
     {
      MqlCalendarEvent ev;
      if(!CalendarEventById(values[i].event_id, ev)) continue;
      if(ev.importance != CALENDAR_IMPORTANCE_HIGH) continue;
      ArrayResize(g_usd_news, stored + 1);
      g_usd_news[stored].event_time = values[i].time;
      g_usd_news[stored].title      = ev.name;
      stored++;
     }
   g_news_banner = StringFormat("Active (%d USD High-Impact +/-24h)", stored);
  }

bool IsTier1UsdShock(const string title)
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
           StringFind(t, "PRESS CONFERENCE") >= 0 || StringFind(t, "FED ") >= 0 || StringFind(t, "POWELL") >= 0 ||
           StringFind(t, "GDP") >= 0 || StringFind(t, "GROSS DOMESTIC") >= 0 || StringFind(t, "PCE") >= 0 ||
           StringFind(t, "PPI") >= 0 || StringFind(t, "PRODUCER PRICE") >= 0 || StringFind(t, "RETAIL SALES") >= 0 ||
           StringFind(t, "UNEMPLOYMENT") >= 0 || StringFind(t, "EMPLOYMENT CHANGE") >= 0 ||
           StringFind(t, "JOBLESS") >= 0 || StringFind(t, "ISM ") >= 0);
  }

int CheckUsdNewsStatus(string &reason)
  {
   reason = "";
   if(!InpEnableNewsGuard || MQLInfoInteger(MQL_TESTER)) return 0;
   datetime now_cal = CalendarNow();
   int worst = 0;
   for(int i = 0; i < ArraySize(g_usd_news); i++)
     {
      double mins_until = (double)(g_usd_news[i].event_time - now_cal) / 60.0;
      if(InpNewsExitBeforeMin > 0 && IsTier1UsdShock(g_usd_news[i].title) &&
         mins_until >= -InpNewsBlockAfterMin && mins_until <= InpNewsExitBeforeMin)
        {
         reason = StringFormat("USD TIER-1 NEWS (%s in %.0fm)", g_usd_news[i].title, mins_until);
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
   if(InpScanSeconds < 1 || InpRiskPercent <= 0.0 || InpRiskPercent > 2.0 || InpDonchianPeriod < 5)
     {
      Print("Jervis NASDAQ v3.00: invalid input parameters.");
      return INIT_PARAMETERS_INCORRECT;
     }

   g_symbol = ResolveNasdaqSymbol();
   if(g_symbol == "")
     {
      Print("Jervis NASDAQ v3.00: could not discover NASDAQ-100 symbol. Set InpBrokerSymbolOverride.");
      return INIT_FAILED;
     }

   g_d1_ema5   = iMA(g_symbol, PERIOD_D1, 5, 0, MODE_EMA, PRICE_CLOSE);
   g_d1_ema20  = iMA(g_symbol, PERIOD_D1, 20, 0, MODE_EMA, PRICE_CLOSE);
   g_d1_ema50  = iMA(g_symbol, PERIOD_D1, 50, 0, MODE_EMA, PRICE_CLOSE);
   g_d1_ema200 = iMA(g_symbol, PERIOD_D1, 200, 0, MODE_EMA, PRICE_CLOSE);
   g_d1_rsi2   = iRSI(g_symbol, PERIOD_D1, 2, PRICE_CLOSE);
   g_d1_atr    = iATR(g_symbol, PERIOD_D1, 14);
   g_h1_atr    = iATR(g_symbol, PERIOD_H1, 14);

   if(g_d1_ema5 == INVALID_HANDLE || g_d1_ema20 == INVALID_HANDLE || g_d1_ema50 == INVALID_HANDLE ||
      g_d1_ema200 == INVALID_HANDLE || g_d1_rsi2 == INVALID_HANDLE || g_d1_atr == INVALID_HANDLE ||
      g_h1_atr == INVALID_HANDLE)
     {
      PrintFormat("Jervis NASDAQ v3.00: failed creating indicators for %s (err=%d).", g_symbol, GetLastError());
      return INIT_FAILED;
     }

   // Start g_last_h1_bar & g_last_d1_bar at 0 so attaching/restarting immediately scans the latest closed bars
   // (protected against chasing by Price-Drift Guard & against double-trading by persistent JERVIS_NQ_BAR dedup)
   g_last_h1_bar = 0;
   g_last_d1_bar = 0;

   g_trade.SetExpertMagicNumber(InpMagic);
   g_trade.SetDeviationInPoints(InpMaxSlippagePoints);
   g_trade.SetAsyncMode(false);

   long login_id     = AccountInfoInteger(ACCOUNT_LOGIN);
   g_peak_key        = StringFormat("JERVIS_NQ3_PEAK_%I64d", login_id);
   g_exec_mutex_key  = StringFormat("JERVIS_NQ_MUTEX_%I64d_%I64u", login_id, InpMagic);
   g_instance_hb_key = StringFormat("JERVIS_NQ_OWNER_%I64d_%I64u", login_id, InpMagic);
   g_instance_ts_key = StringFormat("JERVIS_NQ_HBTS_%I64d_%I64u", login_id, InpMagic);
   g_crabel_day_key  = StringFormat("JERVIS_NQ_CRABEL_DAY_%I64d_%I64u", login_id, InpMagic);

   if(!MQLInfoInteger(MQL_TESTER) && GlobalVariableCheck(g_crabel_day_key))
      g_crabel_traded_day = (int)MathRound(GlobalVariableGet(g_crabel_day_key));

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(!GlobalVariableCheck(g_peak_key) && eq > 0.0)
      GlobalVariableSet(g_peak_key, eq);

   g_multi_chart_warn = false;
   UpdateMultiChartStatus();
   RefreshDashboardControl();
   g_status = "ready (" + g_symbol + ")";
   if(!g_multi_chart_warn)
      WriteHeartbeatToBridge(true);
   RefreshUsdCalendar();
   if(!EventSetTimer(InpScanSeconds))
     {
      Print("Jervis NASDAQ v3.16: EventSetTimer failed.");
      return INIT_FAILED;
     }

   PrintFormat("Jervis Institutional NASDAQ-100 EA v3.16 initialized | Symbol: %s | Magic: %I64u",
               g_symbol, InpMagic);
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
   if(g_d1_ema5   != INVALID_HANDLE) IndicatorRelease(g_d1_ema5);
   if(g_d1_ema20  != INVALID_HANDLE) IndicatorRelease(g_d1_ema20);
   if(g_d1_ema50  != INVALID_HANDLE) IndicatorRelease(g_d1_ema50);
   if(g_d1_ema200 != INVALID_HANDLE) IndicatorRelease(g_d1_ema200);
   if(g_d1_rsi2   != INVALID_HANDLE) IndicatorRelease(g_d1_rsi2);
   if(g_d1_atr    != INVALID_HANDLE) IndicatorRelease(g_d1_atr);
   if(g_h1_atr    != INVALID_HANDLE) IndicatorRelease(g_h1_atr);
   Comment("");
  }

//+------------------------------------------------------------------+
//| Timer loop: manage positions, scan D1 Connors + H1 Crabel/Don    |
//+------------------------------------------------------------------+
void OnTimer()
  {
   UpdateMultiChartStatus();
   RefreshDashboardControl();

   string auth_reason = "";
   if(!AccountAndTerminalAllowed(auth_reason))
     {
      if(!g_multi_chart_warn)
         WriteHeartbeatToBridge(false, "BLOCKED", "BLOCKED: " + auth_reason);
      Comment("JERVIS NASDAQ-100 EA v3.12\nBLOCKED: " + auth_reason);
      return;
     }

   if(g_multi_chart_warn)
     {
      Comment("JERVIS NASDAQ-100 EA v3.12 — STANDBY (Duplicate chart detected; keep on ONE chart only)");
      return;
     }

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq > GlobalVariableGet(g_peak_key))
      GlobalVariableSet(g_peak_key, eq);

   datetime ny_now = GmtToNewYork(CurrentUTC());
   WriteHeartbeatToBridge();
   RefreshUsdCalendar();

   ManageOpenPositions(ny_now);

   if(g_ctrl_master_on && g_ctrl_pair_on)
     {
      if(g_status == "PAUSED via Web Dashboard" || g_status == "NAS100 disabled via Web Dashboard")
         g_status = "active — scanning NAS100";
      ScanConnorsD1(ny_now);
      ScanH1Engines(ny_now);
     }
   else
     {
      g_status = (!g_ctrl_master_on) ? "PAUSED via Web Dashboard" : "NAS100 disabled via Web Dashboard";
     }

   RenderDashboard(ny_now);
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

//+------------------------------------------------------------------+
//| Helpers: engine identification, partial volume, order execution  |
//+------------------------------------------------------------------+
int DetectPositionEngine(const ulong ticket, const string comment)
  {
   string eng_key = StringFormat("JERVIS_NQ_ENG_%I64u", ticket);
   if(GlobalVariableCheck(eng_key))
      return (int)MathRound(GlobalVariableGet(eng_key));
   if(StringFind(comment, "CRABEL") >= 0)   return ENG_CRABEL;
   if(StringFind(comment, "CONNORS") >= 0)  return ENG_CONNORS;
   if(StringFind(comment, "DONCHIAN") >= 0) return ENG_DONCHIAN;
   return ENG_CRABEL;
  }

void CleanupNqVars(const ulong ticket)
  {
   GlobalVariableDel(StringFormat("JERVIS_NQ_R_%I64u", ticket));
   GlobalVariableDel(StringFormat("JERVIS_NQ_PT_%I64u", ticket));
   GlobalVariableDel(StringFormat("JERVIS_NQ_PK_%I64u", ticket));
   GlobalVariableDel(StringFormat("JERVIS_NQ_ENG_%I64u", ticket));
  }

double NormalizePartialVolume(const double open_vol, const double pct)
  {
   if(open_vol <= 0.0 || pct <= 0.0 || pct >= 100.0) return 0.0;
   double step = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MIN);
   if(step <= 0.0 || vmin <= 0.0) return 0.0;
   double cvol = MathFloor(((open_vol * (pct / 100.0)) + 1e-12) / step) * step;
   if(cvol < vmin - 1e-9 || (open_vol - cvol) < vmin - 1e-9) return 0.0;
   int dec = 0;
   double sc = step;
   while(dec < 8 && MathAbs(sc - MathRound(sc)) > 1e-8) { sc *= 10.0; dec++; }
   return NormalizeDouble(cvol, dec);
  }

bool IsTicketInList(const ulong tk, const ulong &list[])
  {
   for(int i = 0; i < ArraySize(list); i++)
      if(list[i] == tk) return true;
   return false;
  }

ulong ResolvePositionTicketFromTrade(const ulong &pre_tickets[], const string expected_comment = "")
  {
   ulong deal = g_trade.ResultDeal();
   if(deal > 0 && HistoryDealSelect(deal))
     {
      ulong pos_id = (ulong)HistoryDealGetInteger(deal, DEAL_POSITION_ID);
      if(pos_id > 0) return pos_id;
     }
   ulong ord = g_trade.ResultOrder();
   if(ord > 0 && PositionSelectByTicket(ord) && !IsTicketInList(ord, pre_tickets))
      return ord;
   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      ulong tk = PositionGetTicket(p);
      if(tk > 0 && !IsTicketInList(tk, pre_tickets) && PositionSelectByTicket(tk) &&
         (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic &&
         PositionGetString(POSITION_SYMBOL) == g_symbol)
        {
         if(expected_comment == "" || PositionGetString(POSITION_COMMENT) == expected_comment)
            return tk;
        }
     }
   return 0;
  }

bool SendMarketOrderWithFallback(const bool is_buy, const double volume,
                                 const double sl_dist, const double tp_dist, const string comment,
                                 ulong &out_ticket, double &out_entry, double &out_sl, double &out_tp)
  {
   out_ticket = 0;
   out_entry  = 0.0;
   out_sl     = 0.0;
   out_tp     = 0.0;

   // Snapshot existing open tickets so ResolvePositionTicketFromTrade never hijacks another engine's position!
   ulong pre_tickets[];
   ArrayResize(pre_tickets, 0);
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk > 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic &&
         PositionGetString(POSITION_SYMBOL) == g_symbol)
        {
         int sz = ArraySize(pre_tickets);
         ArrayResize(pre_tickets, sz + 1);
         pre_tickets[sz] = tk;
        }
     }

   double point     = SymbolInfoDouble(g_symbol, SYMBOL_POINT);
   double tick_size = SymbolInfoDouble(g_symbol, SYMBOL_TRADE_TICK_SIZE);
   int stops_lvl    = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_STOPS_LEVEL);
   int freeze_lvl   = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_FREEZE_LEVEL);
   double min_clear = MathMax(stops_lvl, freeze_lvl) * point + MathMax(point * 2.0, tick_size);
   long exe_mode    = SymbolInfoInteger(g_symbol, SYMBOL_TRADE_EXEMODE);

   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   int fill_idx = 0;
   g_trade.SetTypeFillingBySymbol(g_symbol);

   for(int retry = 0; retry < 6; retry++)
     {
      MqlTick live_tk;
      if(!SymbolInfoTick(g_symbol, live_tk) || live_tk.bid <= 0.0 || live_tk.ask <= 0.0)
        { Sleep(150); continue; }
      double px  = is_buy ? live_tk.ask : live_tk.bid;
      double opp = is_buy ? live_tk.bid : live_tk.ask;
      double eff_sl_dist = MathMax(sl_dist, min_clear);
      double norm_sl = (sl_dist > 0.0)
                       ? NormalizePriceToTick(g_symbol, is_buy ? (px - eff_sl_dist) : (px + eff_sl_dist))
                       : 0.0;
      if(norm_sl > 0.0)
        {
         if(is_buy && norm_sl >= opp - min_clear)
            norm_sl = NormalizePriceToTick(g_symbol, opp - min_clear);
         if(!is_buy && norm_sl <= opp + min_clear)
            norm_sl = NormalizePriceToTick(g_symbol, opp + min_clear);
        }
      double norm_tp = (tp_dist > 0.0)
                       ? NormalizePriceToTick(g_symbol, is_buy ? (px + MathMax(tp_dist, min_clear)) : (px - MathMax(tp_dist, min_clear)))
                       : 0.0;

      bool ok = is_buy ? g_trade.Buy(volume, g_symbol, 0.0, norm_sl, norm_tp, comment)
                       : g_trade.Sell(volume, g_symbol, 0.0, norm_sl, norm_tp, comment);
      uint code = g_trade.ResultRetcode();
      if(ok && (code == TRADE_RETCODE_DONE || code == TRADE_RETCODE_DONE_PARTIAL))
        {
         out_ticket = ResolvePositionTicketFromTrade(pre_tickets, comment);
         out_entry  = (out_ticket > 0 && PositionSelectByTicket(out_ticket))
                      ? PositionGetDouble(POSITION_PRICE_OPEN) : (g_trade.ResultPrice() > 0.0 ? g_trade.ResultPrice() : px);
         out_sl     = (out_ticket > 0 && PositionSelectByTicket(out_ticket)) ? PositionGetDouble(POSITION_SL) : norm_sl;
         out_tp     = (out_ticket > 0 && PositionSelectByTicket(out_ticket)) ? PositionGetDouble(POSITION_TP) : norm_tp;
         return true;
        }
      if(code == TRADE_RETCODE_INVALID_FILL && fill_idx < 3)
        { g_trade.SetTypeFilling(fills[fill_idx++]); continue; }

      if(code == TRADE_RETCODE_INVALID_STOPS &&
         (exe_mode == SYMBOL_TRADE_EXECUTION_MARKET || exe_mode == SYMBOL_TRADE_EXECUTION_EXCHANGE) &&
         norm_sl > 0.0)
        {
         bool ok2 = is_buy ? g_trade.Buy(volume, g_symbol, 0.0, 0.0, 0.0, comment)
                           : g_trade.Sell(volume, g_symbol, 0.0, 0.0, 0.0, comment);
         uint code2 = g_trade.ResultRetcode();
         if(ok2 && (code2 == TRADE_RETCODE_DONE || code2 == TRADE_RETCODE_DONE_PARTIAL))
           {
            out_ticket = ResolvePositionTicketFromTrade(pre_tickets, comment);
            double fill_px = (out_ticket > 0 && PositionSelectByTicket(out_ticket))
                             ? PositionGetDouble(POSITION_PRICE_OPEN) : (g_trade.ResultPrice() > 0.0 ? g_trade.ResultPrice() : px);
            bool attached = false;
            for(int m = 0; m < 4 && !attached; m++)
              {
               if(out_ticket == 0)
                 {
                  Sleep(150);
                  out_ticket = ResolvePositionTicketFromTrade(pre_tickets, comment);
                 }
               if(out_ticket > 0 && PositionSelectByTicket(out_ticket) && fill_px <= 0.0)
                  fill_px = PositionGetDouble(POSITION_PRICE_OPEN);
               MqlTick mtk;
               if(!SymbolInfoTick(g_symbol, mtk) || mtk.bid <= 0.0 || mtk.ask <= 0.0)
                 { Sleep(150); continue; }
               double m_opp = is_buy ? mtk.bid : mtk.ask;
               double m_sl = NormalizePriceToTick(g_symbol, is_buy ? MathMin(fill_px - eff_sl_dist, m_opp - min_clear)
                                                                   : MathMax(fill_px + eff_sl_dist, m_opp + min_clear));
               double m_tp = (tp_dist > 0.0)
                             ? NormalizePriceToTick(g_symbol, is_buy ? MathMax(fill_px + tp_dist, m_opp + min_clear)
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
                  out_ticket = ResolvePositionTicketFromTrade(pre_tickets, comment);
               PrintFormat("Jervis NASDAQ v3.16 CRITICAL: 2-step SL attach failed #%I64u (%u %s); emergency-closing!",
                           out_ticket, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
               if(out_ticket > 0)
                  ClosePositionWithFallback(out_ticket, 0.0);
               else
                 {
                  for(int pp = PositionsTotal() - 1; pp >= 0; pp--)
                    {
                     ulong ptk = PositionGetTicket(pp);
                     if(ptk > 0 && !IsTicketInList(ptk, pre_tickets) &&
                        (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic &&
                        PositionGetString(POSITION_SYMBOL) == g_symbol &&
                        PositionGetDouble(POSITION_SL) <= 0.0)
                        ClosePositionWithFallback(ptk, 0.0);
                    }
                 }
               out_ticket = 0;
               return false;
              }
            return true;
           }
         code = code2;
        }

      if(code == TRADE_RETCODE_REQUOTE || code == TRADE_RETCODE_PRICE_CHANGED ||
         code == TRADE_RETCODE_PRICE_OFF || code == TRADE_RETCODE_INVALID_STOPS ||
         code == TRADE_RETCODE_CONNECTION || code == TRADE_RETCODE_TOO_MANY_REQUESTS)
        { Sleep(150); continue; }
      break;
     }
   return false;
  }

bool ClosePositionWithFallback(const ulong ticket, const double volume)
  {
   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_IOC, ORDER_FILLING_FOK, ORDER_FILLING_RETURN };
   int fill_idx = 0;
   g_trade.SetTypeFillingBySymbol(g_symbol);
   for(int attempt = 0; attempt < 5; attempt++)
     {
      bool ok = (volume > 0.0) ? g_trade.PositionClosePartial(ticket, volume, InpMaxSlippagePoints)
                               : g_trade.PositionClose(ticket, InpMaxSlippagePoints);
      uint code = g_trade.ResultRetcode();
      if(ok && code == TRADE_RETCODE_DONE) return true;
      if(ok && code == TRADE_RETCODE_DONE_PARTIAL)
        {
         if(volume > 0.0 || !PositionSelectByTicket(ticket)) return true;
         Sleep(150);
         continue;
        }
      if(code == TRADE_RETCODE_INVALID_FILL && fill_idx < 3)
        { g_trade.SetTypeFilling(fills[fill_idx++]); continue; }
      if(code == TRADE_RETCODE_REQUOTE || code == TRADE_RETCODE_PRICE_CHANGED ||
         code == TRADE_RETCODE_PRICE_OFF || code == TRADE_RETCODE_CONNECTION ||
         code == TRADE_RETCODE_TOO_MANY_REQUESTS)
        { Sleep(150); continue; }
      PrintFormat("Jervis NASDAQ v3.12 CLOSE FAILED #%I64u vol=%.2f ret=%u (%s)",
                  ticket, volume, code, g_trade.ResultRetcodeDescription());
      break;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Compute today's NY Session Open price (first H1 bar >= 09:00 ET) |
//+------------------------------------------------------------------+
bool GetTodayNyOpen(const datetime ny_now, double &out_ny_open)
  {
   out_ny_open = 0.0;
   MqlRates h1[];
   ArraySetAsSeries(h1, false); // chronological oldest -> newest
   int copied = CopyRates(g_symbol, PERIOD_H1, 0, 24, h1);
   if(copied < 2) return false;
   int target_day = NyDateKey(ny_now);
   for(int i = 0; i < copied; i++)
     {
      datetime bar_ny = ServerBarToNewYork(h1[i].time);
      if(NyDateKey(bar_ny) != target_day) continue;
      MqlDateTime btm;
      TimeToStruct(bar_ny, btm);
      if(btm.hour >= 9)
        {
         out_ny_open = h1[i].open;
         return (out_ny_open > 0.0);
        }
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Active Trade Lifecycle Manager (Engine-Specific Exit Rules)      |
//+------------------------------------------------------------------+
void ManageOpenPositions(const datetime ny_now)
  {
   MqlDateTime nytm;
   TimeToStruct(ny_now, nytm);
   bool eod_now = (nytm.hour > 15 || (nytm.hour == 15 && nytm.min >= 50));

   double d1_atr_buf[1], d1_ema5_buf[1];
   MqlRates closed_d1[1];
   double d1_atr = (CopyBuffer(g_d1_atr, 0, 1, 1, d1_atr_buf) == 1) ? d1_atr_buf[0] : 0.0;
   bool has_d1_bounce = (CopyBuffer(g_d1_ema5, 0, 1, 1, d1_ema5_buf) == 1 &&
                         CopyRates(g_symbol, PERIOD_D1, 1, 1, closed_d1) == 1 &&
                         d1_ema5_buf[0] > 0.0);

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
      string cmt     = PositionGetString(POSITION_COMMENT);
      int eng        = DetectPositionEngine(ticket, cmt);

      int digits     = (int)SymbolInfoInteger(g_symbol, SYMBOL_DIGITS);
      double point   = SymbolInfoDouble(g_symbol, SYMBOL_POINT);
      int stops_lvl  = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_STOPS_LEVEL);
      int freeze_lvl = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_FREEZE_LEVEL);

      MqlTick tick;
      if(!SymbolInfoTick(g_symbol, tick) || tick.bid <= 0.0 || tick.ask <= 0.0) continue;

      string r_key  = StringFormat("JERVIS_NQ_R_%I64u", ticket);
      string pt_key = StringFormat("JERVIS_NQ_PT_%I64u", ticket);
      string pk_key = StringFormat("JERVIS_NQ_PK_%I64u", ticket);
      double init_r = GlobalVariableCheck(r_key) ? GlobalVariableGet(r_key) : 0.0;
      if(init_r <= 0.0 && cur_sl > 0.0)
        {
         init_r = MathAbs(entry - cur_sl);
         GlobalVariableSet(r_key, init_r);
        }

      // 0. Emergency Flatten from Jervis Terminal Control Bridge
      if(g_ctrl_emergency_flatten)
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
           {
            PrintFormat("Jervis NASDAQ v3.12 EMERGENCY FLATTEN #%I64u", ticket);
            CleanupNqVars(ticket);
           }
         continue;
        }

      // 1. USD High-Impact News Exit (for intraday Crabel positions only; Connors/Donchian have wide swing stops)
      bool bridge_news_exit = CsvListMatchesUsdOrIndex(g_ctrl_news_exit);
      if(eng == ENG_CRABEL && (news_state == 2 || bridge_news_exit))
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
           {
            PrintFormat("Jervis NASDAQ v3.12 NEWS EXIT #%I64u: %s", ticket, news_reason != "" ? news_reason : "Bridge NEWS_EXIT");
            CleanupNqVars(ticket);
           }
         continue;
        }

      // 2. Extreme Flash-Volatility Shock Guard (live H1 bar >= 1.50x D1 ATR adverse — immune to normal 09:30 ET open!)
      if(InpEnableShockExit && d1_atr > 0.0 && eng != ENG_CONNORS)
        {
         MqlRates live_h1[1];
         if(CopyRates(g_symbol, PERIOD_H1, 0, 1, live_h1) == 1)
           {
            double bar_rng = live_h1[0].high - live_h1[0].low;
            bool adverse   = is_buy ? (live_h1[0].close < live_h1[0].open) : (live_h1[0].close > live_h1[0].open);
            if(adverse && bar_rng >= 1.50 * d1_atr)
              {
               g_shock_cooldown_end = BrokerNow() + 1800;
               if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
                 {
                  PrintFormat("Jervis NASDAQ v3.12 FLASH-SHOCK EXIT #%I64u (bar=%.1f >= 1.5*D1_ATR)", ticket, bar_rng);
                  CleanupNqVars(ticket);
                 }
               continue;
              }
           }
        }

      // 3. ENGINE A (CRABEL): Mandatory 15:50 ET End-of-Day Flatten + Prior-Day Carry Guard
      bool crabel_stale_day = (NyDateKey(ServerBarToNewYork(op_tm)) < NyDateKey(ny_now));
      if(eng == ENG_CRABEL && (eod_now || crabel_stale_day))
        {
         if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
           {
            PrintFormat("Jervis NASDAQ v3.12 CRABEL EOD FLATTEN #%I64u (%s)",
                        ticket, crabel_stale_day ? "overnight carry" : "15:50 ET");
            CleanupNqVars(ticket);
           }
         continue;
        }

      // 4. ENGINE B (CONNORS): D1 Bounce Exit (Close > D1 EMA5 after >= 1 trading day) or Max Hold Days
      if(eng == ENG_CONNORS)
        {
         int d1_bars_held = iBarShift(g_symbol, PERIOD_D1, op_tm, false);
         if(d1_bars_held < 0)
            d1_bars_held = (int)((BrokerNow() - op_tm) / 86400);
         if(d1_bars_held >= 1 && has_d1_bounce && closed_d1[0].close > d1_ema5_buf[0])
           {
            if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
              {
               PrintFormat("Jervis NASDAQ v3.12 CONNORS BOUNCE EXIT #%I64u (D1 Close > EMA5 after %dd)", ticket, d1_bars_held);
               CleanupNqVars(ticket);
              }
            continue;
           }
         if(InpConnorsMaxHoldDays > 0 && d1_bars_held >= InpConnorsMaxHoldDays)
           {
            if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
              {
               PrintFormat("Jervis NASDAQ v3.12 CONNORS MAX-HOLD EXIT #%I64u (%dd)", ticket, d1_bars_held);
               CleanupNqVars(ticket);
              }
            continue;
           }
         continue; // Connors trades rely solely on D1 EMA5 bounce exit + catastrophe SL!
        }

      // 5. ENGINE C (DONCHIAN): Weekend-safe 72 trading-bar max hold + optional Synthetic Risk-Free BE
      if(eng == ENG_DONCHIAN)
        {
         int h1_bars_held = iBarShift(g_symbol, PERIOD_H1, op_tm, false);
         if(h1_bars_held < 0) h1_bars_held = (int)((BrokerNow() - op_tm) / 3600);
         if(InpDonchianMaxHoldHours > 0 && h1_bars_held >= InpDonchianMaxHoldHours)
           {
            if(InpAutoTrade && ClosePositionWithFallback(ticket, 0.0))
              {
               PrintFormat("Jervis NASDAQ v3.12 DONCHIAN MAX-HOLD EXIT #%I64u (%dh)", ticket, h1_bars_held);
               CleanupNqVars(ticket);
              }
            continue;
           }

         if(InpDonchianUseSynthBE && init_r > 0.0)
           {
            double mark = is_buy ? tick.bid : tick.ask;
            double r_mult = ((is_buy ? (mark - entry) : (entry - mark)) / init_r);
            double peak_r = GlobalVariableCheck(pk_key) ? GlobalVariableGet(pk_key) : 0.0;
            if(r_mult > peak_r) { peak_r = r_mult; GlobalVariableSet(pk_key, peak_r); }

            double tick_size   = SymbolInfoDouble(g_symbol, SYMBOL_TRADE_TICK_SIZE);
            double sl_eps      = MathMax(point, tick_size) * 0.5;
            double freeze_dist = freeze_lvl * point;
            if(freeze_dist > 0.0 && ((cur_sl > 0.0 && MathAbs(mark - cur_sl) <= freeze_dist) ||
                                     (cur_tp > 0.0 && MathAbs(mark - cur_tp) <= freeze_dist)))
               continue;
            double min_stp = MathMax(stops_lvl, freeze_lvl) * point + MathMax(point * 2.0, tick_size);
            int pt_stage = GlobalVariableCheck(pt_key) ? (int)MathRound(GlobalVariableGet(pt_key)) : 0;

            if(r_mult >= 1.15 || pt_stage >= 1)
              {
               if(pt_stage < 1 && InpAutoTrade)
                 {
                  double cvol = NormalizePartialVolume(volume, 25.0);
                  if(cvol > 0.0 && ClosePositionWithFallback(ticket, cvol))
                    { pt_stage = 1; GlobalVariableSet(pt_key, 1.0); }
                  else if(cvol <= 0.0)
                    { pt_stage = 1; GlobalVariableSet(pt_key, 1.0); }
                 }
               if(pt_stage >= 1)
                 {
                  double synth_sl = NormalizePriceToTick(g_symbol, is_buy ? (entry - init_r * 0.28) : (entry + init_r * 0.28));
                  bool better = is_buy ? (cur_sl <= 0.0 || synth_sl > cur_sl + sl_eps) : (cur_sl <= 0.0 || synth_sl < cur_sl - sl_eps);
                  bool valid  = is_buy ? (synth_sl < tick.bid - min_stp) : (synth_sl > tick.ask + min_stp);
                  if(better && valid && InpAutoTrade)
                    {
                     if(g_trade.PositionModify(ticket, synth_sl, cur_tp)) cur_sl = synth_sl;
                     else PrintFormat("Jervis NASDAQ v3.16 SYNTH-BE SL FAILED #%I64u ret=%u (%s)",
                                      ticket, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
                    }
                 }
              }
            if(r_mult >= 1.75 || peak_r >= 1.75)
              {
               double lock_sl = NormalizePriceToTick(g_symbol, is_buy ? (entry + init_r * 0.55) : (entry - init_r * 0.55));
               bool better = is_buy ? (cur_sl <= 0.0 || lock_sl > cur_sl + sl_eps) : (cur_sl <= 0.0 || lock_sl < cur_sl - sl_eps);
               bool valid  = is_buy ? (lock_sl < tick.bid - min_stp) : (lock_sl > tick.ask + min_stp);
               if(better && valid && InpAutoTrade)
                 {
                  if(!g_trade.PositionModify(ticket, lock_sl, cur_tp))
                     PrintFormat("Jervis NASDAQ v3.12 PROFIT-LOCK SL FAILED #%I64u ret=%u (%s)",
                                 ticket, g_trade.ResultRetcode(), g_trade.ResultRetcodeDescription());
                 }
              }
           }
        }
     }
  }

//+------------------------------------------------------------------+
//| Execute validated NASDAQ order with mutex & engine tagging       |
//+------------------------------------------------------------------+
bool ExecuteNasdaqEntry(const datetime ny_now, const int eng, const int side,
                        const double sl_dist_in, const double tp_rr, const datetime bar_ts,
                        const string tag, const string grade = "A", const string entry_reason = "",
                        const double ref_close = 0.0, const datetime cur_bar_ts = 0)
  {
   g_last_entry_transient = false;
   MqlTick tick;
   if(!SymbolInfoTick(g_symbol, tick) || tick.bid <= 0.0 || tick.ask <= 0.0)
     { g_last_entry_transient = true; return false; }

   double spread = tick.ask - tick.bid;
   if(spread > InpMaxSpreadIndexPts)
     { g_last_entry_transient = true; g_status = StringFormat("spread filter (%.2f)", spread); return false; }

   int digits       = (int)SymbolInfoInteger(g_symbol, SYMBOL_DIGITS);
   double point     = SymbolInfoDouble(g_symbol, SYMBOL_POINT);
   int stops_lvl    = (int)SymbolInfoInteger(g_symbol, SYMBOL_TRADE_STOPS_LEVEL);
   double min_stops = MathMax(stops_lvl * point, point * 5.0) + spread;
   double sl_dist   = MathMax(MathMax(sl_dist_in, InpMinSLIndexPts), min_stops);

   double entry   = (side == 1) ? tick.ask : tick.bid;

   // Smart Price-Drift + 30m Window Freshness Guard (applied ONLY when a real H1 signal triggers!)
   if(!MQLInfoInteger(MQL_TESTER) && cur_bar_ts > 0)
     {
      long age_sec = (long)(BrokerNow() - cur_bar_ts);
      if(InpMaxBarAgeSeconds > 0 && age_sec > InpMaxBarAgeSeconds)
        {
         g_status = StringFormat("%s %s expired (%dm into H1)", tag, side == 1 ? "BUY" : "SELL", (int)(age_sec / 60));
         return false;
        }
      if(ref_close > 0.0 && InpMaxEntryChaseR > 0.0 && sl_dist > 0.0)
        {
         double adverse_r = (side == 1 ? (entry - ref_close) : (ref_close - entry)) / sl_dist;
         if(adverse_r > InpMaxEntryChaseR)
           {
            g_last_entry_transient = true; // Retry if price pulls back inside <=0.25R within 30m!
            g_status = StringFormat("%s %s chased (+%.2fR > %.2fR) — waiting pullback", tag, side == 1 ? "BUY" : "SELL", adverse_r, InpMaxEntryChaseR);
            return false;
           }
        }
     }

   double sl      = NormalizePriceToTick(g_symbol, side == 1 ? (entry - sl_dist) : (entry + sl_dist));
   double tp_dist = (tp_rr > 0.0) ? (sl_dist * tp_rr) : 0.0;

   if(!AcquireExecutionMutex(g_exec_mutex_key, 500))
     { g_last_entry_transient = true; return false; }

   long login_id = AccountInfoInteger(ACCOUNT_LOGIN);
   string bar_key = StringFormat("JERVIS_NQ_BAR_%I64d_%d", login_id, eng);
   if(!MQLInfoInteger(MQL_TESTER) && GlobalVariableCheck(bar_key) &&
      (datetime)GlobalVariableGet(bar_key) == bar_ts)
     { ReleaseExecutionMutex(g_exec_mutex_key); return false; }

   string risk_reason = "";
   if(!RiskGatesPass(ny_now, eng, risk_reason))
     {
      g_status = "blocked: " + risk_reason;
      ReleaseExecutionMutex(g_exec_mutex_key);
      return false;
     }

   double vol = CalculateRiskVolume(side, entry, sl, grade);
   if(vol <= 0.0)
     {
      g_status = "blocked: min lot exceeds risk budget";
      ReleaseExecutionMutex(g_exec_mutex_key);
      return false;
     }

   if(!InpAutoTrade || g_ctrl_shadow_mode)
     {
      g_status = StringFormat("[%s] %s %s vol=%.2f", g_ctrl_shadow_mode ? "SHADOW" : "SIGNAL", side == 1 ? "BUY" : "SELL", tag, vol);
      ReleaseExecutionMutex(g_exec_mutex_key);
      return false;
     }

   // Persist bar dedup across MT5 restarts (never GlobalVariableTemp!)
   if(!MQLInfoInteger(MQL_TESTER))
      GlobalVariableSet(bar_key, (double)bar_ts);

   ulong ticket = 0;
   double fill_entry = 0.0, fill_sl = 0.0, fill_tp = 0.0;
   if(SendMarketOrderWithFallback(side == 1, vol, sl_dist, tp_dist, "Jervis NQ " + tag, ticket, fill_entry, fill_sl, fill_tp))
     {
      if(ticket > 0)
        {
         double actual_r = (fill_entry > 0.0 && fill_sl > 0.0) ? MathAbs(fill_entry - fill_sl) : sl_dist;
         GlobalVariableSet(StringFormat("JERVIS_NQ_R_%I64u", ticket), actual_r);
         GlobalVariableSet(StringFormat("JERVIS_NQ_PK_%I64u", ticket), 0.0);
         GlobalVariableSet(StringFormat("JERVIS_NQ_ENG_%I64u", ticket), (double)eng);
         if(entry_reason != "")
            LogNqTradeReasonToBridge(ticket, grade, entry_reason);
        }
      g_status = StringFormat("OPENED %s %.2f lots [%s %s]", side == 1 ? "BUY" : "SELL", vol, grade, tag);
      PrintFormat("Jervis NASDAQ v3.17 OPENED %s %s #%I64u vol=%.2f entry=%.*f SL=%.*f TP=%.*f | [%s] %s",
                  side == 1 ? "BUY" : "SELL", g_symbol, ticket, vol, digits, fill_entry, digits, fill_sl, digits, fill_tp,
                  grade, (entry_reason != "" ? entry_reason : tag));
      ReleaseExecutionMutex(g_exec_mutex_key);
      return true;
     }

   if(!MQLInfoInteger(MQL_TESTER)) GlobalVariableDel(bar_key);
   uint rc = g_trade.ResultRetcode();
   g_last_entry_transient = (rc == TRADE_RETCODE_MARKET_CLOSED || rc == TRADE_RETCODE_REQUOTE ||
                             rc == TRADE_RETCODE_PRICE_CHANGED || rc == TRADE_RETCODE_PRICE_OFF ||
                             rc == TRADE_RETCODE_CONNECTION || rc == TRADE_RETCODE_TOO_MANY_REQUESTS);
   g_status = "order error: " + g_trade.ResultRetcodeDescription();
   PrintFormat("Jervis NASDAQ v3.16 ORDER FAILED %s %s (%s): ret=%u (%s)",
               side == 1 ? "BUY" : "SELL", g_symbol, tag, rc, g_trade.ResultRetcodeDescription());
   ReleaseExecutionMutex(g_exec_mutex_key);
   return false;
  }

//+------------------------------------------------------------------+
//| ENGINE B: Connors D1 RSI(2)<15 OR IBS<0.20 Bull Dip-Buy Bounce   |
//+------------------------------------------------------------------+
void ScanConnorsD1(const datetime ny_now)
  {
   if(!InpEnableConnors || !g_ctrl_connors_on) return;
   MqlDateTime nytm;
   TimeToStruct(ny_now, nytm);
   if(nytm.day_of_week == 0 || nytm.day_of_week == 6) return;

   MqlRates d1[];
   ArraySetAsSeries(d1, true);
   if(CopyRates(g_symbol, PERIOD_D1, 0, 4, d1) < 4) return;
   // On UTC+0 brokers (e.g. Exness) that print a 2-hour Sunday micro-bar, use Friday's full D1 bar (shift=2)
   int d1_shift = 1;
   MqlDateTime d1_tm;
   TimeToStruct(d1[1].time, d1_tm);
   if(d1_tm.day_of_week == 0)
      d1_shift = 2;
   datetime closed_d1 = d1[d1_shift].time;
   if(closed_d1 == g_last_d1_bar) return;

   double e5[1], e200[1], rsi2[1], atr_d[1];
   if(CopyBuffer(g_d1_ema5,   0, d1_shift, 1, e5)    != 1 ||
      CopyBuffer(g_d1_ema200, 0, d1_shift, 1, e200)  != 1 ||
      CopyBuffer(g_d1_rsi2,   0, d1_shift, 1, rsi2)  != 1 ||
      CopyBuffer(g_d1_atr,    0, d1_shift, 1, atr_d) != 1)
      return;
   if(!IsValidInd(e5[0]) || !IsValidInd(e200[0]) || !IsValidInd(atr_d[0]) ||
      !MathIsValidNumber(rsi2[0]) || rsi2[0] < 0.0 || rsi2[0] > 100.0)
      return;

   if(d1[d1_shift].close <= e200[0]) { g_last_d1_bar = closed_d1; return; }
   if(InpConnorsReqBelowEma5 && d1[d1_shift].close >= e5[0]) { g_last_d1_bar = closed_d1; return; }
   double rng = d1[d1_shift].high - d1[d1_shift].low;
   if(rng <= 0.0) { g_last_d1_bar = closed_d1; return; }
   double ibs = (d1[d1_shift].close - d1[d1_shift].low) / rng;

   if(rsi2[0] < InpConnorsRsi2Max || ibs < InpConnorsIbsMax)
     {
      // Retry across daily 17:00-18:00 ET market break & rollover spread; expire only after 18h into D1 bar!
      long d1_age_sec = (long)(BrokerNow() - d1[0].time);
      if(!MQLInfoInteger(MQL_TESTER) && d1_age_sec >= 18 * 3600)
        { g_last_d1_bar = closed_d1; return; }
      string news_reason = "";
      if(CheckUsdNewsStatus(news_reason) > 0 || CsvListMatchesUsdOrIndex(g_ctrl_blocked_ccy) || CsvListMatchesUsdOrIndex(g_ctrl_news_blackout))
         return;
      MqlTick tk;
      if(!SymbolInfoTick(g_symbol, tk) || tk.bid <= 0.0 || tk.ask <= 0.0) return;
      if((tk.ask - tk.bid) > InpMaxSpreadIndexPts) return;
      string why = StringFormat("Connors D1 Bull Dip-Buy | D1>EMA200 & Close<EMA5 | RSI(2)=%.1f, IBS=%.2f -> Bounce Exit >EMA5",
                                rsi2[0], ibs);
      if(ExecuteNasdaqEntry(ny_now, ENG_CONNORS, 1, InpConnorsSlD1AtrMult * atr_d[0], 0.0, closed_d1, "CONNORS", "A+", why))
         g_last_d1_bar = closed_d1;
      else if(!g_last_entry_transient)
         g_last_d1_bar = closed_d1;
     }
   else
     {
      g_last_d1_bar = closed_d1;
     }
  }

//+------------------------------------------------------------------+
//| Check whether Crabel already traded today (persists across restart)|
//+------------------------------------------------------------------+
bool HasCrabelTradedToday(const datetime ny_now)
  {
   int today_key = NyDateKey(ny_now);
   if(g_crabel_traded_day == today_key) return true;
   if(!MQLInfoInteger(MQL_TESTER) && g_crabel_day_key != "" && GlobalVariableCheck(g_crabel_day_key))
     {
      if((int)MathRound(GlobalVariableGet(g_crabel_day_key)) == today_key)
        { g_crabel_traded_day = today_key; return true; }
     }
   datetime since = StartOfNyDayServerTime(ny_now);
   if(HistorySelect(since, HistoryUpperBound()))
     {
      for(int i = 0; i < HistoryDealsTotal(); i++)
        {
         ulong tk = HistoryDealGetTicket(i);
         if(tk == 0) continue;
         if((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
         if(HistoryDealGetInteger(tk, DEAL_ENTRY) != DEAL_ENTRY_IN) continue;
         string cmt = HistoryDealGetString(tk, DEAL_COMMENT);
         StringToUpper(cmt);
         if(StringFind(cmt, "CRABEL") >= 0)
           {
            g_crabel_traded_day = today_key;
            if(!MQLInfoInteger(MQL_TESTER) && g_crabel_day_key != "")
               GlobalVariableSet(g_crabel_day_key, (double)today_key);
            return true;
           }
        }
     }
   return false;
  }

//+------------------------------------------------------------------+
//| ENGINES A & C: Crabel NY Vol Breakout + H1 Donchian(20) Breakout |
//+------------------------------------------------------------------+
void ScanH1Engines(const datetime ny_now)
  {
   MqlDateTime nytm;
   TimeToStruct(ny_now, nytm);
   if(nytm.day_of_week == 0 || nytm.day_of_week == 6) { g_status = "weekend closed"; return; }

   string news_reason = "";
   if(CheckUsdNewsStatus(news_reason) > 0) { g_status = "blocked: " + news_reason; return; }
   if(CsvListMatchesUsdOrIndex(g_ctrl_blocked_ccy) || CsvListMatchesUsdOrIndex(g_ctrl_news_blackout))
     { g_status = "blocked: bridge currency/news guard"; return; }
   if(BrokerNow() < g_shock_cooldown_end) { g_status = "flash-shock cooldown"; return; }

   int need_bars = InpDonchianPeriod + 5;
   MqlRates h1[];
   ArraySetAsSeries(h1, true);
   if(CopyRates(g_symbol, PERIOD_H1, 0, need_bars, h1) < need_bars) { g_status = "loading H1 bars"; return; }
   datetime closed_bar = h1[1].time;
   if(closed_bar == g_last_h1_bar) return;

   double d1_e20[1], d1_e50[1], d1_e200[1], d1_atr[1], h1_atr[1];
   MqlRates d1[1];
   if(CopyBuffer(g_d1_ema20,  0, 1, 1, d1_e20)  != 1 ||
      CopyBuffer(g_d1_ema50,  0, 1, 1, d1_e50)  != 1 ||
      CopyBuffer(g_d1_ema200, 0, 1, 1, d1_e200) != 1 ||
      CopyBuffer(g_d1_atr,    0, 1, 1, d1_atr)  != 1 ||
      CopyBuffer(g_h1_atr,    0, 1, 1, h1_atr)  != 1 ||
      CopyRates(g_symbol, PERIOD_D1, 1, 1, d1)  != 1)
     { g_status = "syncing D1/H1 indicators"; return; }
   if(!IsValidInd(d1_e20[0]) || !IsValidInd(d1_e50[0]) || !IsValidInd(d1_e200[0]) ||
      !IsValidInd(d1_atr[0]) || !IsValidInd(h1_atr[0]))
     { g_status = "syncing D1/H1 indicators"; return; }

   double weekly_open = iOpen(g_symbol, PERIOD_W1, 0);
   if(weekly_open <= 0.0) { g_status = "waiting Weekly Open"; return; }

   // Check spread BEFORE stamping g_last_h1_bar so a 2s top-of-hour spike retries within InpMaxBarAgeSeconds
   MqlTick sp_tk;
   if(!SymbolInfoTick(g_symbol, sp_tk) || sp_tk.bid <= 0.0 || sp_tk.ask <= 0.0) return;
   if((sp_tk.ask - sp_tk.bid) > InpMaxSpreadIndexPts)
     { g_status = StringFormat("spread filter (%.2f — waiting settle)", sp_tk.ask - sp_tk.bid); return; }

   double a1 = h1_atr[0];
   double ad = d1_atr[0];
   if(a1 <= 0.0 || ad <= 0.0) return;

   // Skip extreme > 1.20x D1 ATR flash-spike candles (immune to overnight H1 ATR shrinkage!)
   if((h1[1].high - h1[1].low) > 1.20 * ad) { g_last_h1_bar = closed_bar; g_status = "H1 spike bar skipped"; return; }

   // Derive NY session clock from the closed H1 bar's broker server close time (immune to PC clock skew!)
   datetime bar_close_ny = ServerBarToNewYork(closed_bar + 3600);
   MqlDateTime btm;
   TimeToStruct(bar_close_ny, btm);
   int ny_mins = btm.hour * 60 + btm.min;
   bool is_friday = (btm.day_of_week == 5);
   int today_key = NyDateKey(bar_close_ny);

   bool any_transient_retry = false;
   bool any_signal_attempted = false;

   // --- ENGINE A: Toby Crabel Post-IB NY Volatility Breakout (11:00-14:55 ET, D1-ATR SL) ---
   if(InpEnableCrabel && g_ctrl_crabel_on && !(InpCrabelSkipFriday && is_friday) &&
      !HasCrabelTradedToday(bar_close_ny) && ny_mins >= InpCrabelStartHourET * 60 && ny_mins < 15 * 60)
     {
      double ny_open = 0.0;
      if(GetTodayNyOpen(bar_close_ny, ny_open))
        {
         double thr = InpCrabelAtrMult * ad;
         double crabel_sl = InpCrabelSlD1AtrMult * ad;
         if(h1[1].close > ny_open + thr && h1[1].close > h1[1].open && d1[0].close > d1_e200[0])
           {
            any_signal_attempted = true;
            double rng_b = MathMax(h1[1].high - h1[1].low, 1e-9);
            double clv_b = (h1[1].close - h1[1].low) / rng_b;
            string grd_b = (clv_b >= 0.55) ? "A+" : "A";
            string why = StringFormat("Crabel Post-IB NY BUY | > NY Open + %.2fx D1_ATR | D1>EMA200 | CLV=%.2f | 15:50 ET EOD", InpCrabelAtrMult, clv_b);
            if(ExecuteNasdaqEntry(bar_close_ny, ENG_CRABEL, 1, crabel_sl, InpCrabelTargetRR, closed_bar, "CRABEL", grd_b, why, h1[1].close, h1[0].time))
              {
               g_crabel_traded_day = today_key;
               if(!MQLInfoInteger(MQL_TESTER) && g_crabel_day_key != "")
                  GlobalVariableSet(g_crabel_day_key, (double)today_key);
              }
            else if(g_last_entry_transient) any_transient_retry = true;
           }
         else if(h1[1].close < ny_open - thr && h1[1].close < h1[1].open && d1[0].close < d1_e50[0])
           {
            any_signal_attempted = true;
            double rng_s = MathMax(h1[1].high - h1[1].low, 1e-9);
            double clv_s = (h1[1].high - h1[1].close) / rng_s;
            string grd_s = (clv_s >= 0.55) ? "A" : "B";
            string why = StringFormat("Crabel Post-IB NY SELL | < NY Open - %.2fx D1_ATR | D1<EMA50 | CLV=%.2f | 15:50 ET EOD", InpCrabelAtrMult, clv_s);
            if(ExecuteNasdaqEntry(bar_close_ny, ENG_CRABEL, -1, crabel_sl, InpCrabelTargetRR, closed_bar, "CRABEL", grd_s, why, h1[1].close, h1[0].time))
              {
               g_crabel_traded_day = today_key;
               if(!MQLInfoInteger(MQL_TESTER) && g_crabel_day_key != "")
                  GlobalVariableSet(g_crabel_day_key, (double)today_key);
              }
            else if(g_last_entry_transient) any_transient_retry = true;
           }
        }
     }

   // --- ENGINE C: H1 Institutional Donchian(20) Post-IB Breakout (11:00-15:55 ET) ---
   if(InpEnableDonchian && g_ctrl_donchian_on && !(InpDonchianSkipFriday && is_friday) &&
      ny_mins >= InpDonchianStartHourET * 60 && ny_mins < 16 * 60 && weekly_open > 0.0)
     {
      int d1_dir = 0;
      if(d1[0].close > d1_e20[0] && d1_e20[0] > d1_e50[0]) d1_dir = 1;
      else if(d1[0].close < d1_e20[0] && d1_e20[0] < d1_e50[0]) d1_dir = -1;

      if(d1_dir != 0)
        {
         double hi_n = h1[2].high, lo_n = h1[2].low;
         for(int k = 3; k < 2 + InpDonchianPeriod; k++)
           { if(h1[k].high > hi_n) hi_n = h1[k].high; if(h1[k].low < lo_n) lo_n = h1[k].low; }
         double prev_hi = h1[3].high, prev_lo = h1[3].low;
         for(int k = 4; k < 3 + InpDonchianPeriod; k++)
           { if(h1[k].high > prev_hi) prev_hi = h1[k].high; if(h1[k].low < prev_lo) prev_lo = h1[k].low; }

         double don_tp = InpDonchianUseSynthBE ? MathMax(InpDonchianTargetRR, 2.70) : InpDonchianTargetRR;
         if(d1_dir == 1 && h1[1].close > weekly_open && h1[1].close > hi_n && h1[2].close <= prev_hi && h1[1].close > h1[1].open)
           {
            any_signal_attempted = true;
            double rng_db = MathMax(h1[1].high - h1[1].low, 1e-9);
            double clv_db = (h1[1].close - h1[1].low) / rng_db;
            string grd_db = (clv_db >= 0.55) ? "A+" : "A";
            string why = StringFormat("Post-IB H1 Donchian(%d) BUY | D1 EMA20>50 + Weekly Open | CLV=%.2f -> %.2fR TP",
                                      InpDonchianPeriod, clv_db, don_tp);
            if(!ExecuteNasdaqEntry(bar_close_ny, ENG_DONCHIAN, 1, InpDonchianSlH1AtrMult * a1, don_tp, closed_bar, "DONCHIAN", grd_db, why, h1[1].close, h1[0].time) && g_last_entry_transient)
               any_transient_retry = true;
           }
         else if(d1_dir == -1 && h1[1].close < weekly_open && h1[1].close < lo_n && h1[2].close >= prev_lo && h1[1].close < h1[1].open)
           {
            any_signal_attempted = true;
            double rng_ds = MathMax(h1[1].high - h1[1].low, 1e-9);
            double clv_ds = (h1[1].high - h1[1].close) / rng_ds;
            string grd_ds = (clv_ds >= 0.55) ? "A" : "B";
            string why = StringFormat("Post-IB H1 Donchian(%d) SELL | D1 EMA20<50 + Weekly Open | CLV=%.2f -> %.2fR TP",
                                      InpDonchianPeriod, clv_ds, don_tp);
            if(!ExecuteNasdaqEntry(bar_close_ny, ENG_DONCHIAN, -1, InpDonchianSlH1AtrMult * a1, don_tp, closed_bar, "DONCHIAN", grd_ds, why, h1[1].close, h1[0].time) && g_last_entry_transient)
               any_transient_retry = true;
           }
        }
     }

   if(!any_transient_retry)
      g_last_h1_bar = closed_bar;

   if(!any_signal_attempted)
      g_status = StringFormat("scanning | D1>%s200 | H1 ATR=%.1f | D1 ATR=%.1f",
                              (d1[0].close > d1_e200[0]) ? "ABOVE " : "BELOW ", a1, ad);
  }

//+------------------------------------------------------------------+
//| Risk Gates (Max 2 open, max 1 per engine, magic-isolated limits) |
//+------------------------------------------------------------------+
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

int CountTodayNasdaqLosses(const datetime ny_now)
  {
   datetime since = StartOfNyDayServerTime(ny_now);
   if(!HistorySelect(since, HistoryUpperBound())) return 0;
   double scratch_floor = MathMax(0.25, AccountInfoDouble(ACCOUNT_BALANCE) * 0.0005);
   ulong cand_pos[];
   ArrayResize(cand_pos, 0);
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0) continue;
      if(HistoryDealGetString(tk, DEAL_SYMBOL) != g_symbol) continue;
      long ent = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(ent != DEAL_ENTRY_OUT && ent != DEAL_ENTRY_OUT_BY && ent != DEAL_ENTRY_INOUT) continue;
      ulong pid = (ulong)HistoryDealGetInteger(tk, DEAL_POSITION_ID);
      bool dup = false;
      for(int k = 0; k < ArraySize(cand_pos); k++) if(cand_pos[k] == pid) { dup = true; break; }
      if(!dup && pid > 0) { int n = ArraySize(cand_pos); ArrayResize(cand_pos, n + 1); cand_pos[n] = pid; }
     }
   int losses = 0;
   for(int k = 0; k < ArraySize(cand_pos); k++)
     {
      if(!PositionBelongsToMagic(cand_pos[k], InpMagic)) continue;
      if(PositionTotalNetPnl(cand_pos[k]) < -scratch_floor) losses++;
     }
   return losses;
  }

bool RiskGatesPass(const datetime ny_now, const int eng, string &reason)
  {
   bool is_hedging = (AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);
   int base_max = is_hedging ? InpMaxOpenPositions : 1;
   int max_open = (g_ctrl_file_active && g_ctrl_max_open > 0) ? MathMin(base_max, g_ctrl_max_open) : base_max;
   int total_own = 0;
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != g_symbol) continue;
      if(!is_hedging) { reason = "position already open on symbol (netting)"; return false; }
      if((ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      total_own++;
      if(DetectPositionEngine(tk, PositionGetString(POSITION_COMMENT)) == eng)
        { reason = "engine already has open position"; return false; }
     }
   if(total_own >= max_open)
     { reason = StringFormat("max open positions (%d/%d)", total_own, max_open); return false; }

   if(InpMaxLossesPerDay > 0 && CountTodayNasdaqLosses(ny_now) >= InpMaxLossesPerDay)
     { reason = StringFormat("daily loss count lockout (%d)", InpMaxLossesPerDay); return false; }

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
      for(int k = 0; k < ArraySize(pos_ids); k++) if(pos_ids[k] == pid) { dup = true; break; }
      if(!dup) { int n = ArraySize(pos_ids); ArrayResize(pos_ids, n + 1); pos_ids[n] = pid; }
     }
   double total = 0.0;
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
         total += HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP)
                  + HistoryDealGetDouble(tk, DEAL_COMMISSION) + HistoryDealGetDouble(tk, DEAL_FEE);
        }
     }
   return total;
  }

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

double CalculateRiskVolume(const int dir, const double entry, const double sl, const string grade = "A")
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
   double free_mgn  = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   double eff_risk  = EffectiveGradeRiskPct(grade);
   if(eff_risk <= 0.0) return 0.0;
   double risk_cash = equity * (eff_risk / 100.0);
   double raw_vol   = risk_cash / loss_per_lot;

   double margin_1lot = 0.0;
   if(OrderCalcMargin(otype, g_symbol, 1.0, entry, margin_1lot) && margin_1lot > 0.0)
     {
      double mgn_budget = MathMin(equity * 0.25, MathMax(0.0, free_mgn) * 0.80);
      double max_margin_vol = mgn_budget / margin_1lot;
      if(raw_vol > max_margin_vol) raw_vol = max_margin_vol;
     }

   double step = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_MAX);
   double vlim = SymbolInfoDouble(g_symbol, SYMBOL_VOLUME_LIMIT);
   if(vlim > 0.0)
     {
      double existing_vol = 0.0;
      for(int p = 0; p < PositionsTotal(); p++)
        {
         ulong tk = PositionGetTicket(p);
         if(tk > 0 && PositionGetString(POSITION_SYMBOL) == g_symbol)
            existing_vol += PositionGetDouble(POSITION_VOLUME);
        }
      double rem_lim = MathMax(0.0, vlim - existing_vol);
      if(rem_lim < vmax) vmax = rem_lim;
     }
   if(step <= 0.0 || vmin <= 0.0 || vmax <= 0.0) return 0.0;

   double vol = MathFloor((raw_vol + 1e-12) / step) * step;
   if(vol < vmin - 1e-9) return 0.0;
   if(vol > vmax) vol = MathFloor((vmax + 1e-12) / step) * step;

   int dec = 0;
   double sc = step;
   while(dec < 8 && MathAbs(sc - MathRound(sc)) > 1e-8) { sc *= 10.0; dec++; }
   return NormalizeDouble(vol, dec);
  }

void RenderDashboard(const datetime ny_now)
  {
   string mode_str = ((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO) ? "DEMO" : "LIVE";
   string run_str = (!g_ctrl_master_on || !g_ctrl_pair_on) ? "PAUSED (DASHBOARD)" : (g_ctrl_shadow_mode ? "SHADOW MODE" : (InpAutoTrade ? "AUTO-TRADE ON" : "SCAN ONLY"));
   int own_open = 0;
   for(int p = 0; p < PositionsTotal(); p++)
     {
      ulong tk = PositionGetTicket(p);
      if(tk != 0 && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic && PositionGetString(POSITION_SYMBOL) == g_symbol)
         own_open++;
     }

   datetime h1_cur = iTime(g_symbol, PERIOD_H1, 0);
   int rem_sec = (h1_cur > 0) ? (int)MathMax(0, 3600 - (long)(BrokerNow() - h1_cur)) : 0;
   string next_h1_str = StringFormat("%02dm %02ds", rem_sec / 60, rem_sec % 60);
   double disp_risk = (g_ctrl_file_active && g_ctrl_effective_risk_pct >= 0.0) ? MathMin(g_ctrl_effective_risk_pct, InpRiskPercent * 1.5) : InpRiskPercent;

   string out = StringFormat("JERVIS NASDAQ-100 EA v3.17 | %s | %s | %s\n",
                             AccountInfoString(ACCOUNT_SERVER), mode_str, run_str);
   if(g_multi_chart_warn)
      out += "WARNING: Duplicate NASDAQ EA chart detected! Keep on ONE chart only.\n";
   out += StringFormat("Symbol: %s | NY Time: %s ET | Next H1: %s | Open: %d/%d | Risk: %.2f%% | Drift<=%.2fR\n",
                       g_symbol, TimeToString(ny_now, TIME_MINUTES), next_h1_str, own_open, InpMaxOpenPositions, disp_risk, InpMaxEntryChaseR);
   out += StringFormat("Engines: Crabel %s | Connors D1 %s | H1 Donchian %s\n",
                       (InpEnableCrabel && g_ctrl_crabel_on) ? "ON" : "OFF",
                       (InpEnableConnors && g_ctrl_connors_on) ? "ON" : "OFF",
                       (InpEnableDonchian && g_ctrl_donchian_on) ? "ON" : "OFF");
   out += StringFormat("USD News Guard: %s | Crabel EOD: 15:50 ET\n", g_news_banner);
   out += "------------------------------------------------------------------\n";
   out += "Status: " + g_status + "\n";
   Comment(out);
  }
//+------------------------------------------------------------------+
