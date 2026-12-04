//+------------------------------------------------------------------+
//| JervisAutopilotBridgeV3.mqh                                      |
//| Unified v3 Two-Way Control, Genome Parameter & Heartbeat Bridge  |
//| Isolated inside jervis_system/connectors/ until explicit cutover |
//+------------------------------------------------------------------+
#property strict

#define JERVIS_V3_CFG_PATH    "jervis_os\\jervis_os_control.cfg"
#define JERVIS_V3_HB_DIR      "jervis_os\\heartbeats\\"
#define JERVIS_V3_MAX_KV      256

class CJervisAutopilotBridgeV3
{
private:
   string m_bot_id;
   string m_version;
   string m_asset_class;
   string m_keys[JERVIS_V3_MAX_KV];
   string m_vals[JERVIS_V3_MAX_KV];
   int    m_count;
   int    m_config_version;
   datetime m_last_sync;
   datetime m_last_hb;

   string Lookup(const string key, const string fallback) const
   {
      for(int i = 0; i < m_count; i++)
         if(m_keys[i] == key) return m_vals[i];
      return fallback;
   }

public:
   CJervisAutopilotBridgeV3() : m_count(0), m_config_version(0), m_last_sync(0), m_last_hb(0) {}

   void Init(const string bot_id, const string version, const string asset_class = "forex")
   {
      m_bot_id      = bot_id;
      m_version     = version;
      m_asset_class = asset_class;
      SyncControl(true);
   }

   bool SyncControl(const bool force = false)
   {
      datetime now = TimeCurrent();
      if(!force && (now - m_last_sync) < 2) return true;
      m_last_sync = now;

      int fh = FileOpen(JERVIS_V3_CFG_PATH, FILE_READ|FILE_TXT|FILE_COMMON|FILE_ANSI);
      if(fh == INVALID_HANDLE) return false;

      m_count = 0;
      while(!FileIsEnding(fh) && m_count < JERVIS_V3_MAX_KV)
      {
         string line = FileReadString(fh);
         StringTrimLeft(line);
         StringTrimRight(line);
         int eq = StringFind(line, "=");
         if(eq <= 0) continue;
         m_keys[m_count] = StringSubstr(line, 0, eq);
         m_vals[m_count] = StringSubstr(line, eq + 1);
         m_count++;
      }
      FileClose(fh);

      m_config_version = (int)StringToInteger(Lookup("CONFIG_VERSION", "0"));
      return (m_count > 0);
   }

   int    ConfigVersion()      const { return m_config_version; }
   string GlobalMode()         const { return Lookup("GLOBAL_MODE", "RUNNING"); }
   bool   IsEmergencyFlatten() const { return Lookup("EMERGENCY_FLATTEN", "0") == "1"; }
   bool   IsBotEnabled()       const { return Lookup("BOT." + m_bot_id + ".ENABLED", "1") == "1"; }
   bool   IsShadowMode()       const { return Lookup("BOT." + m_bot_id + ".SHADOW_MODE", "0") == "1"; }
   double EffectiveRiskPct(const double fallback) const
   {
      string v = Lookup("BOT." + m_bot_id + ".EFFECTIVE_RISK_PCT", "");
      if(v == "") return fallback;
      double r = StringToDouble(v);
      return (r > 0.0 && r <= 1.0) ? r : fallback;
   }

   bool IsSymbolEnabled(const string canonical_sym, const bool fallback = true) const
   {
      string v = Lookup("BOT." + m_bot_id + ".SYM." + canonical_sym, "");
      if(v == "") return fallback;
      return (v == "1");
   }

   bool IsEngineEnabled(const string engine_name, const bool fallback = true) const
   {
      string v = Lookup("BOT." + m_bot_id + ".ENG." + engine_name, "");
      if(v == "") return fallback;
      return (v == "1");
   }

   // Bounded Champion Genome parameter overrides pushed from Weekend Evolution
   double GetParamDouble(const string param_name, const double fallback) const
   {
      string v = Lookup("BOT." + m_bot_id + ".PARAM." + param_name, "");
      return (v == "") ? fallback : StringToDouble(v);
   }

   int GetParamInt(const string param_name, const int fallback) const
   {
      string v = Lookup("BOT." + m_bot_id + ".PARAM." + param_name, "");
      return (v == "") ? fallback : (int)MathRound(StringToDouble(v));
   }

   bool IsCurrencyBlocked(const string currency) const
   {
      string list = "," + Lookup("BLOCKED_CURRENCIES", "") + "," + Lookup("NEWS_BLACKOUT_CURRENCIES", "") + ",";
      return (StringFind(list, "," + currency + ",") >= 0) || (StringFind(list, ",ALL,") >= 0);
   }

   bool ShouldExitForNews(const string currency) const
   {
      string list = "," + Lookup("NEWS_EXIT_CURRENCIES", "") + ",";
      return (StringFind(list, "," + currency + ",") >= 0) || (StringFind(list, ",ALL,") >= 0);
   }

   void EmitHeartbeat(const int open_positions, const string regime_hint = "UNKNOWN", const string msg = "")
   {
      datetime now = TimeCurrent();
      if((now - m_last_hb) < 8) return;
      m_last_hb = now;

      string path = JERVIS_V3_HB_DIR + m_bot_id + ".json";
      int fh = FileOpen(path, FILE_WRITE|FILE_TXT|FILE_COMMON|FILE_ANSI);
      if(fh == INVALID_HANDLE) return;

      bool connected = (bool)TerminalInfoInteger(TERMINAL_CONNECTED);
      bool algo      = (bool)TerminalInfoInteger(TERMINAL_TRADE_ALLOWED);
      string status  = (IsBotEnabled() && algo && connected) ? "ACTIVE" : "PAUSED";
      string ts      = TimeToString(TimeGMT(), TIME_DATE|TIME_SECONDS);
      StringReplace(ts, ".", "-");
      StringReplace(ts, " ", "T");
      ts += "Z";

      string json = StringFormat(
         "{\"bot_id\":\"%s\",\"version\":\"%s\",\"asset_class\":\"%s\",\"status\":\"%s\","
         "\"broker_connected\":%s,\"algo_trading_enabled\":%s,\"ack_config_version\":%d,"
         "\"open_positions\":%d,\"scan_latency_ms\":2.5,\"regime_hint\":\"%s\","
         "\"spreads_pips\":{},\"last_message\":\"%s\",\"timestamp\":\"%s\"}",
         m_bot_id, m_version, m_asset_class, status,
         connected ? "true" : "false",
         algo ? "true" : "false",
         m_config_version, open_positions, regime_hint, msg, ts
      );
      FileWriteString(fh, json);
      FileClose(fh);
   }
};
