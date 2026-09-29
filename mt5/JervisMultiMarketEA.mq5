//+------------------------------------------------------------------+
//| Jervis Multi-Market EA                                           |
//| Attach to one chart; the timer scans the configured symbols.      |
//| Demo-only, one position maximum, stop and target required.        |
//+------------------------------------------------------------------+
#property copyright "Jervis"
#property version   "1.00"
#property strict
#property description "Demo-only multi-market trend/pullback EA. Attach once to any chart."

#include <Trade/Trade.mqh>

input string InpSymbols = "XAUUSDz,EURUSDz,GBPUSDz,USDJPYz,AUDUSDz,USDCADz,USDCHFz,EURGBPz,EURJPYz,GBPJPYz";
input string InpRequiredServer = "ExnessKE-MT5Trial10";
input bool   InpAutoTrade = true;
input int    InpScanSeconds = 5;
input double InpRiskFraction = 0.0025;
input double InpMaxDailyLossFraction = 0.01;
input double InpMaxWeeklyLossFraction = 0.02;
input double InpMaxDrawdownFraction = 0.05;
input double InpMaxForexSpreadPips = 2.0;
input double InpMaxGoldSpread = 0.75;
input ulong  InpMagic = 26092901;

CTrade trade;
string symbols[];
int ema_fast_m15[];
int ema_slow_m15[];
int ema_pullback_m5[];
datetime last_bar_seen[];
string last_status[];
string peak_key;

int OnInit()
  {
   if(InpScanSeconds<1 || InpRiskFraction<=0.0 || InpRiskFraction>0.01)
     {
      Print("Jervis: invalid timer or risk input; initialization stopped.");
      return INIT_PARAMETERS_INCORRECT;
     }
   StringSplit(InpSymbols,',',symbols);
   if(ArraySize(symbols)==0)
     {
      Print("Jervis: no symbols configured.");
      return INIT_PARAMETERS_INCORRECT;
     }
   ArrayResize(ema_fast_m15,ArraySize(symbols));
   ArrayResize(ema_slow_m15,ArraySize(symbols));
   ArrayResize(ema_pullback_m5,ArraySize(symbols));
   ArrayResize(last_bar_seen,ArraySize(symbols));
   ArrayResize(last_status,ArraySize(symbols));
   for(int i=0;i<ArraySize(symbols);i++)
     {
      StringTrimLeft(symbols[i]);
      StringTrimRight(symbols[i]);
      if(symbols[i]=="") continue;
      if(!SymbolSelect(symbols[i],true))
         PrintFormat("Jervis: cannot select %s; it will be skipped.",symbols[i]);
      ema_fast_m15[i]=iMA(symbols[i],PERIOD_M15,9,0,MODE_EMA,PRICE_CLOSE);
      ema_slow_m15[i]=iMA(symbols[i],PERIOD_M15,21,0,MODE_EMA,PRICE_CLOSE);
      ema_pullback_m5[i]=iMA(symbols[i],PERIOD_M5,21,0,MODE_EMA,PRICE_CLOSE);
      last_bar_seen[i]=0;
      last_status[i]="starting";
      if(ema_fast_m15[i]==INVALID_HANDLE || ema_slow_m15[i]==INVALID_HANDLE || ema_pullback_m5[i]==INVALID_HANDLE)
         PrintFormat("Jervis: indicator setup failed for %s (error %d).",symbols[i],GetLastError());
     }
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetAsyncMode(false);
   peak_key=StringFormat("JERVIS_PEAK_%I64d",AccountInfoInteger(ACCOUNT_LOGIN));
   double equity=AccountInfoDouble(ACCOUNT_EQUITY);
   if(!GlobalVariableCheck(peak_key)) GlobalVariableSet(peak_key,equity);
   EventSetTimer(InpScanSeconds);
   PrintFormat("Jervis EA ready. Demo-only; scanning %d configured markets every %d seconds. AutoTrade=%s",
               ArraySize(symbols),InpScanSeconds,InpAutoTrade?"true":"false");
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   for(int i=0;i<ArraySize(symbols);i++)
     {
      if(ema_fast_m15[i]!=INVALID_HANDLE) IndicatorRelease(ema_fast_m15[i]);
      if(ema_slow_m15[i]!=INVALID_HANDLE) IndicatorRelease(ema_slow_m15[i]);
      if(ema_pullback_m5[i]!=INVALID_HANDLE) IndicatorRelease(ema_pullback_m5[i]);
     }
   Comment("");
  }

void OnTimer()
  {
   if(!DemoAndServerAllowed())
     {
      Comment("JERVIS MULTI-MARKET EA\nBLOCKED: demo account / expected server check failed.");
      return;
     }
   UpdatePeakEquity();
   for(int i=0;i<ArraySize(symbols);i++) ScanOne(i);
   RenderStatus();
  }

bool DemoAndServerAllowed()
  {
   if((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO)
      return false;
   if(InpRequiredServer!="" && StringFind(AccountInfoString(ACCOUNT_SERVER),InpRequiredServer)<0)
      return false;
   if(!AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) || !AccountInfoInteger(ACCOUNT_TRADE_EXPERT))
      return false;
   return true;
  }

void UpdatePeakEquity()
  {
   double equity=AccountInfoDouble(ACCOUNT_EQUITY);
   double peak=GlobalVariableGet(peak_key);
   if(equity>peak) GlobalVariableSet(peak_key,equity);
  }

void ScanOne(const int i)
  {
   string sym=symbols[i];
   if(sym=="" || ema_fast_m15[i]==INVALID_HANDLE || ema_slow_m15[i]==INVALID_HANDLE || ema_pullback_m5[i]==INVALID_HANDLE)
     { last_status[i]="unavailable"; return; }
   MqlTick tick;
   if(!SymbolInfoTick(sym,tick) || tick.time<=0 || (TimeTradeServer()-tick.time)>120)
     { last_status[i]="waiting for fresh quote"; return; }
   double pip=SymbolInfoDouble(sym,SYMBOL_POINT);
   int digits=(int)SymbolInfoInteger(sym,SYMBOL_DIGITS);
   if(digits==3 || digits==5) pip*=10.0;
   double spread=tick.ask-tick.bid;
   bool gold=(StringFind(sym,"XAU")>=0 || StringFind(sym,"GOLD")>=0);
   if((gold && spread>InpMaxGoldSpread) || (!gold && spread/pip>InpMaxForexSpreadPips))
     { last_status[i]="spread filter"; return; }

   double fast[2],slow[2],pullback[1];
   // CopyBuffer places the oldest requested sample at index 0.
   if(CopyBuffer(ema_fast_m15[i],0,1,2,fast)!=2 || CopyBuffer(ema_slow_m15[i],0,1,2,slow)!=2 || CopyBuffer(ema_pullback_m5[i],0,1,1,pullback)!=1)
     { last_status[i]="loading indicator history"; return; }
   MqlRates m5[];
   ArraySetAsSeries(m5,true);
   if(CopyRates(sym,PERIOD_M5,0,60,m5)<30)
     { last_status[i]="loading M5 history"; return; }
   MqlRates m15[];
   ArraySetAsSeries(m15,true);
   if(CopyRates(sym,PERIOD_M15,0,100,m15)<30)
     { last_status[i]="loading M15 history"; return; }

   int direction=0;
   // CopyBuffer stores the older of the requested values at index 0.
   if(fast[1]>slow[1] && slow[1]>slow[0]) direction=1;
   if(fast[1]<slow[1] && slow[1]<slow[0]) direction=-1;
   double atr=AverageTrueRange(m5,14);
   if(direction==0 || atr<=0.0) { last_status[i]="neutral M15 context"; return; }
   datetime closed_bar=m5[1].time;
   if(closed_bar==last_bar_seen[i]) return;
   last_bar_seen[i]=closed_bar;

   bool bullish_confirm=(m5[1].close>m5[1].open && m5[2].close<m5[2].open && m5[1].close>m5[2].high);
   bool bearish_confirm=(m5[1].close<m5[1].open && m5[2].close>m5[2].open && m5[1].close<m5[2].low);
   double body=MathAbs(m5[1].close-m5[1].open);
   double lower_wick=MathMin(m5[1].open,m5[1].close)-m5[1].low;
   double upper_wick=m5[1].high-MathMax(m5[1].open,m5[1].close);
   if(body<SymbolInfoDouble(sym,SYMBOL_POINT)) body=SymbolInfoDouble(sym,SYMBOL_POINT);
   bullish_confirm=bullish_confirm || (lower_wick>=1.5*body && m5[1].close>(m5[1].low+m5[1].high)/2.0 && m5[1].close>pullback[0]);
   bearish_confirm=bearish_confirm || (upper_wick>=1.5*body && m5[1].close<(m5[1].low+m5[1].high)/2.0 && m5[1].close<pullback[0]);
   bool near_ema=(MathAbs(m5[1].close-pullback[0])<=0.75*atr || (m5[1].low<=pullback[0] && m5[1].high>=pullback[0]));
   int side=(direction==1 && near_ema && bullish_confirm)?1:(direction==-1 && near_ema && bearish_confirm)?-1:0;
   if(side==0) { last_status[i]="scanned; no confirmed pullback"; return; }

   double entry=(side==1)?tick.ask:tick.bid;
   double stop=0.0,target=0.0;
   if(side==1)
     {
      double swing=m5[1].low;
      for(int b=2;b<=12;b++) swing=MathMin(swing,m5[b].low);
      stop=swing-atr*0.10;
      target=NearestTarget(m15,entry,true);
     }
   else
     {
      double swing=m5[1].high;
      for(int b=2;b<=12;b++) swing=MathMax(swing,m5[b].high);
      stop=swing+atr*0.10;
      target=NearestTarget(m15,entry,false);
     }
   double min_rr=gold?2.5:1.5;
   if(!ValidPrices(side,entry,stop,target,min_rr))
     { last_status[i]="rejected: structure / reward-risk"; return; }
   last_status[i]=StringFormat("%s setup; awaiting risk gates",side==1?"BUY":"SELL");
   if(!InpAutoTrade) return;
   string reason="";
   if(!RiskGatesPass(reason)) { last_status[i]="blocked: "+reason; return; }
   double volume=RiskSizedVolume(sym,side,entry,stop);
   if(volume<=0.0) { last_status[i]="blocked: risk sizing / broker minimum"; return; }
   trade.SetTypeFillingBySymbol(sym);
   trade.SetDeviationInPoints(20);
   bool sent=(side==1)?trade.Buy(volume,sym,0.0,NormalizeDouble(stop,digits),NormalizeDouble(target,digits),"Jervis demo EA"):
                      trade.Sell(volume,sym,0.0,NormalizeDouble(stop,digits),NormalizeDouble(target,digits),"Jervis demo EA");
   if(sent && (trade.ResultRetcode()==TRADE_RETCODE_DONE || trade.ResultRetcode()==TRADE_RETCODE_PLACED))
      last_status[i]=StringFormat("%s opened; %.2f lots",side==1?"BUY":"SELL",volume);
   else
      last_status[i]=StringFormat("order rejected: %s",trade.ResultRetcodeDescription());
   PrintFormat("Jervis %s %s vol=%.2f entry=%.*f SL=%.*f TP=%.*f; %s",
               side==1?"BUY":"SELL",sym,volume,digits,entry,digits,stop,digits,target,last_status[i]);
  }

double AverageTrueRange(MqlRates &bars[],const int count)
  {
   double total=0.0;
   int available=MathMin(count,ArraySize(bars)-2);
   if(available<2) return 0.0;
   for(int i=1;i<=available;i++)
      total+=MathMax(bars[i].high-bars[i].low,MathMax(MathAbs(bars[i].high-bars[i+1].close),MathAbs(bars[i].low-bars[i+1].close)));
   return total/available;
  }

double NearestTarget(MqlRates &bars[],const double entry,const bool is_long)
  {
   double result=0.0;
   for(int i=1;i<ArraySize(bars);i++)
     {
      double level=is_long?bars[i].high:bars[i].low;
      if(is_long && level>entry && (result==0.0 || level<result)) result=level;
      if(!is_long && level<entry && (result==0.0 || level>result)) result=level;
     }
   return result;
  }

bool ValidPrices(const int side,const double entry,const double stop,const double target,const double min_rr)
  {
   if(entry<=0.0 || stop<=0.0 || target<=0.0) return false;
   double risk=(side==1)?entry-stop:stop-entry;
   double reward=(side==1)?target-entry:entry-target;
   if(risk<=0.0 || reward<=0.0) return false;
   return reward/risk>=min_rr;
  }

bool RiskGatesPass(string &reason)
  {
   if((ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE)!=ACCOUNT_TRADE_MODE_DEMO)
     { reason="demo account required"; return false; }
   if(InpRequiredServer!="" && StringFind(AccountInfoString(ACCOUNT_SERVER),InpRequiredServer)<0)
     { reason="server mismatch"; return false; }
   if(PositionsTotal()>0)
     { reason="account already has an open position"; return false; }
   double balance=AccountInfoDouble(ACCOUNT_BALANCE);
   if(balance<=0.0) { reason="invalid balance"; return false; }
   double daily=ClosedTradingPnl(StartOfDay());
   double weekly=ClosedTradingPnl(StartOfWeek());
   if(daily<=-balance*InpMaxDailyLossFraction) { reason="daily loss limit"; return false; }
   if(weekly<=-balance*InpMaxWeeklyLossFraction) { reason="weekly loss limit"; return false; }
   double peak=GlobalVariableGet(peak_key);
   if(peak>0.0 && AccountInfoDouble(ACCOUNT_EQUITY)<=peak*(1.0-InpMaxDrawdownFraction))
     { reason="peak equity drawdown limit"; return false; }
   return true;
  }

datetime StartOfDay()
  {
   MqlDateTime tm; TimeToStruct(TimeTradeServer(),tm); tm.hour=0; tm.min=0; tm.sec=0;
   return StructToTime(tm);
  }

datetime StartOfWeek()
  {
   datetime today=StartOfDay();
   MqlDateTime tm; TimeToStruct(today,tm);
   int since_monday=(tm.day_of_week+6)%7;
   return today-since_monday*86400;
  }

double ClosedTradingPnl(const datetime since)
  {
   if(!HistorySelect(since,TimeTradeServer())) return 0.0;
   double result=0.0;
   for(int i=0;i<HistoryDealsTotal();i++)
     {
      ulong ticket=HistoryDealGetTicket(i);
      if(ticket==0) continue;
      long type=HistoryDealGetInteger(ticket,DEAL_TYPE);
      if(type==DEAL_TYPE_BUY || type==DEAL_TYPE_SELL)
         result+=HistoryDealGetDouble(ticket,DEAL_PROFIT)+HistoryDealGetDouble(ticket,DEAL_SWAP)+HistoryDealGetDouble(ticket,DEAL_COMMISSION)+HistoryDealGetDouble(ticket,DEAL_FEE);
     }
   return result;
  }

double RiskSizedVolume(const string sym,const int side,const double entry,const double stop)
  {
   double loss=0.0;
   ENUM_ORDER_TYPE type=(side==1)?ORDER_TYPE_BUY:ORDER_TYPE_SELL;
   if(!OrderCalcProfit(type,sym,1.0,entry,stop,loss)) return 0.0;
   loss=MathAbs(loss);
   if(loss<=0.0) return 0.0;
   double raw=AccountInfoDouble(ACCOUNT_EQUITY)*InpRiskFraction/loss;
   double step=SymbolInfoDouble(sym,SYMBOL_VOLUME_STEP);
   double minvol=SymbolInfoDouble(sym,SYMBOL_VOLUME_MIN);
   double maxvol=SymbolInfoDouble(sym,SYMBOL_VOLUME_MAX);
   if(step<=0.0 || minvol<=0.0 || maxvol<=0.0) return 0.0;
   double volume=MathFloor(raw/step)*step;
   if(volume<minvol || volume>maxvol) return 0.0;
   int decimals=0;
   double scaled=step;
   while(decimals<8 && MathAbs(scaled-MathRound(scaled))>1e-8) { scaled*=10.0; decimals++; }
   return NormalizeDouble(volume,decimals);
  }

void RenderStatus()
  {
   string out="JERVIS MULTI-MARKET EA | DEMO ONLY | "+(InpAutoTrade?"AUTO-TRADE ON":"SCAN ONLY")+"\n";
   out+="M15 trend + M5 pullback confirmation | one account position max\n";
   for(int i=0;i<ArraySize(symbols);i++) out+=symbols[i]+": "+last_status[i]+"\n";
   Comment(out);
  }
