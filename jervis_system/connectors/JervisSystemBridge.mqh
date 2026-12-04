//+------------------------------------------------------------------+
//| JervisSystemBridge.mqh — Phase 1 Two-Way Control & Telemetry SDK |
//|                                                                  |
//| Non-destructive connector ready for opt-in inclusion in any EA   |
//| (JervisMultiMarketEA, JervisNasdaqEA, JarvisScalperEA).          |
//| Reads:  Common\Files\jervis_os\jervis_os_control.cfg             |
//| Writes: Common\Files\jervis_os\heartbeats\<bot_id>.json          |
//|         Common\Files\jervis_os\scanner_events.ndjson             |
//+------------------------------------------------------------------+
#property strict

#define JERVIS_OS_DIR           "jervis_os\\"
#define JERVIS_OS_CONTROL_FILE  "jervis_os\\jervis_os_control.cfg"
#define JERVIS_OS_SCANNER_LOG   "jervis_os\\scanner_events.ndjson"

struct JervisOsControlState
{
   int    config_version;
   string global_mode;
   bool   allow_new_entries;
   bool   emergency_flatten;
   double throttle_multiplier;
   string blocked_currencies;
   string blocked_clusters;
   string news_blackout_currencies;
   string news_exit_currencies;
   string watchdog_state;
   string portfolio_regime;
   bool   shadow_mode;
   bool   bot_enabled;
   double effective_risk_pct;
   int    max_open_positions;
   bool   loaded;
};

class CJervisSystemBridge
{
private:
   string m_bot_id;
   string m_version;
   string m_asset_class;
   string m_keys[];
   string m_vals[];
   int    m_count;
   JervisOsControlState m_state;

   string Lookup(const string key, const string fallback = "") const
   {
      for(int i = 0; i < m_count; i++)
      {
         if(m_keys[i] == key)
            return m_vals[i];
      }
      return fallback;
   }

   string JsonEscape(const string text) const
   {
      string out = text;
      StringReplace(out, "\\", "\\\\");
      StringReplace(out, "\"", "\\\"");
      StringReplace(out, "\n", " ");
      StringReplace(out, "\r", " ");
      return out;
   }

public:
   CJervisSystemBridge(const string bot_id, const string version, const string asset_class = "forex")
   {
      m_bot_id      = bot_id;
      m_version     = version;
      m_asset_class = asset_class;
      m_count       = 0;
      m_state.config_version      = 0;
      m_state.global_mode         = "RUNNING";
      m_state.allow_new_entries   = true;
      m_state.emergency_flatten   = false;
      m_state.throttle_multiplier = 1.0;
      m_state.blocked_currencies       = "";
      m_state.blocked_clusters         = "";
      m_state.news_blackout_currencies = "";
      m_state.news_exit_currencies     = "";
      m_state.watchdog_state           = "HEALTHY";
      m_state.portfolio_regime         = "UNKNOWN";
      m_state.shadow_mode              = false;
      m_state.bot_enabled              = true;
      m_state.effective_risk_pct  = 0.50;
      m_state.max_open_positions  = 2;
      m_state.loaded              = false;
   }

   //--- Pull latest atomic control packet published by Jervis Supervisor
   bool SyncControl(const double fallback_risk_pct, const int fallback_max_open)
   {
      int handle = FileOpen(JERVIS_OS_CONTROL_FILE, FILE_READ | FILE_TXT | FILE_COMMON | FILE_SHARE_READ | FILE_ANSI);
      if(handle == INVALID_HANDLE)
      {
         m_state.loaded             = false;
         m_state.effective_risk_pct = fallback_risk_pct;
         m_state.max_open_positions = fallback_max_open;
         return false;
      }

      m_count = 0;
      ArrayResize(m_keys, 0);
      ArrayResize(m_vals, 0);

      while(!FileIsEnding(handle))
      {
         string line = FileReadString(handle);
         StringTrimLeft(line);
         StringTrimRight(line);
         int sep = StringFind(line, "=");
         if(sep <= 0)
            continue;
         string k = StringSubstr(line, 0, sep);
         string v = StringSubstr(line, sep + 1);
         ArrayResize(m_keys, m_count + 1);
         ArrayResize(m_vals, m_count + 1);
         m_keys[m_count] = k;
         m_vals[m_count] = v;
         m_count++;
      }
      FileClose(handle);

      string prefix = "BOT." + m_bot_id;
      m_state.config_version      = (int)StringToInteger(Lookup("CONFIG_VERSION", "0"));
      m_state.global_mode         = Lookup("GLOBAL_MODE", "RUNNING");
      m_state.allow_new_entries   = (StringToInteger(Lookup("ALLOW_NEW_ENTRIES", "1")) == 1);
      m_state.emergency_flatten   = (StringToInteger(Lookup("EMERGENCY_FLATTEN", "0")) == 1);
      m_state.throttle_multiplier = StringToDouble(Lookup("THROTTLE_MULTIPLIER", "1.0"));
      m_state.blocked_currencies       = Lookup("BLOCKED_CURRENCIES", "");
      m_state.blocked_clusters         = Lookup("BLOCKED_CLUSTERS", "");
      m_state.news_blackout_currencies = Lookup("NEWS_BLACKOUT_CURRENCIES", "");
      m_state.news_exit_currencies     = Lookup("NEWS_EXIT_CURRENCIES", "");
      m_state.watchdog_state           = Lookup("WATCHDOG_STATE", "HEALTHY");
      m_state.portfolio_regime         = Lookup("PORTFOLIO_REGIME", "UNKNOWN");
      m_state.shadow_mode              = (StringToInteger(Lookup(prefix + ".SHADOW_MODE", "0")) == 1);
      m_state.bot_enabled              = (StringToInteger(Lookup(prefix + ".ENABLED", "1")) == 1);
      m_state.effective_risk_pct  = StringToDouble(Lookup(prefix + ".EFFECTIVE_RISK_PCT", DoubleToString(fallback_risk_pct, 4)));
      m_state.max_open_positions  = (int)StringToInteger(Lookup(prefix + ".MAX_OPEN", IntegerToString(fallback_max_open)));
      m_state.loaded              = true;
      return true;
   }

   bool CanOpenNewTrades() const
   {
      if(!m_state.loaded) return true;
      return m_state.allow_new_entries && m_state.bot_enabled && !m_state.shadow_mode && !m_state.emergency_flatten;
   }

   bool IsShadowDemoted() const
   {
      return m_state.loaded && m_state.shadow_mode;
   }

   string PortfolioRegime() const
   {
      return m_state.portfolio_regime;
   }

   bool IsEmergencyFlattenActive() const
   {
      return m_state.loaded && m_state.emergency_flatten;
   }

   double EffectiveRiskPercent(const double fallback_risk_pct) const
   {
      if(!m_state.loaded) return fallback_risk_pct;
      return m_state.effective_risk_pct;
   }

   bool IsSymbolEnabled(const string canonical_symbol) const
   {
      if(!m_state.loaded) return true;
      string key = "BOT." + m_bot_id + ".SYM." + canonical_symbol;
      return (StringToInteger(Lookup(key, "1")) == 1);
   }

   bool IsEngineEnabled(const string engine_name) const
   {
      if(!m_state.loaded) return true;
      string key = "BOT." + m_bot_id + ".ENG." + engine_name;
      return (StringToInteger(Lookup(key, "1")) == 1);
   }

   bool IsCurrencyBlocked(const string currency_code) const
   {
      if(!m_state.loaded || StringLen(m_state.blocked_currencies) == 0)
         return false;
      return StringFind("," + m_state.blocked_currencies + ",", "," + currency_code + ",") >= 0;
   }

   bool IsCurrencyInNewsBlackout(const string currency_code) const
   {
      if(!m_state.loaded || StringLen(m_state.news_blackout_currencies) == 0)
         return false;
      if(StringFind("," + m_state.news_blackout_currencies + ",", ",ALL,") >= 0)
         return true;
      return StringFind("," + m_state.news_blackout_currencies + ",", "," + currency_code + ",") >= 0;
   }

   bool ShouldExitForNews(const string currency_code) const
   {
      if(!m_state.loaded || StringLen(m_state.news_exit_currencies) == 0)
         return false;
      if(StringFind("," + m_state.news_exit_currencies + ",", ",ALL,") >= 0)
         return true;
      return StringFind("," + m_state.news_exit_currencies + ",", "," + currency_code + ",") >= 0;
   }

   //--- Emit live heartbeat JSON so Jervis Control Center sees bot health & config ACK
   bool WriteHeartbeat(const string status, const int open_positions, const double scan_latency_ms,
                       const string regime_hint, const string last_message) const
   {
      string path = JERVIS_OS_DIR + "heartbeats\\" + m_bot_id + ".json";
      int handle = FileOpen(path, FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_SHARE_READ | FILE_ANSI);
      if(handle == INVALID_HANDLE)
         return false;

      string ts = TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS);
      StringReplace(ts, ".", "-");
      StringReplace(ts, " ", "T");
      ts += "Z";

      bool connected = (bool)TerminalInfoInteger(TERMINAL_CONNECTED);
      bool algo_ok   = (bool)TerminalInfoInteger(TERMINAL_TRADE_ALLOWED);

      string json = StringFormat(
         "{\"bot_id\":\"%s\",\"version\":\"%s\",\"asset_class\":\"%s\",\"status\":\"%s\","
         "\"broker_connected\":%s,\"algo_trading_enabled\":%s,\"ack_config_version\":%d,"
         "\"open_positions\":%d,\"scan_latency_ms\":%.2f,\"regime_hint\":\"%s\","
         "\"last_message\":\"%s\",\"timestamp\":\"%s\"}",
         JsonEscape(m_bot_id), JsonEscape(m_version), JsonEscape(m_asset_class), JsonEscape(status),
         connected ? "true" : "false", algo_ok ? "true" : "false", m_state.config_version,
         open_positions, scan_latency_ms, JsonEscape(regime_hint), JsonEscape(last_message), ts
      );
      FileWriteString(handle, json);
      FileClose(handle);
      return true;
   }

   //--- Append a single "Why No Trade?" / Signal telemetry line to append-only NDJSON log
   bool LogScannerDecision(const string canonical_symbol, const string engine, const string action,
                           const string reason_code, const string detail, const double spread_pips = 0.0) const
   {
      int handle = FileOpen(JERVIS_OS_SCANNER_LOG,
                            FILE_READ | FILE_WRITE | FILE_TXT | FILE_COMMON | FILE_SHARE_READ | FILE_ANSI);
      if(handle == INVALID_HANDLE)
         return false;
      FileSeek(handle, 0, SEEK_END);

      string ts = TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS);
      StringReplace(ts, ".", "-");
      StringReplace(ts, " ", "T");
      ts += "Z";

      string line = StringFormat(
         "{\"bot_id\":\"%s\",\"canonical_symbol\":\"%s\",\"engine\":\"%s\",\"action\":\"%s\","
         "\"reason_code\":\"%s\",\"detail\":\"%s\",\"spread_pips\":%.2f,\"timestamp\":\"%s\"}\n",
         JsonEscape(m_bot_id), JsonEscape(canonical_symbol), JsonEscape(engine), JsonEscape(action),
         JsonEscape(reason_code), JsonEscape(detail), spread_pips, ts
      );
      FileWriteString(handle, line);
      FileClose(handle);
      return true;
   }
};
