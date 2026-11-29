//@lang=wrun-ts
strategy({ initialCapital: 10000, qtyType: "percentOfEquity", qtyValue: 10, commissionPercent: 0.005, pyramiding: 1 });
param.int("or_mins", 15, { min: 5, max: 30, label: "Opening Range Minutes (09:30 ET)", group: "1. NASDAQ NY Session (ET, Auto-DST)" });
param.bool("use_session", true, { label: "Trade NY Cash Session Only (09:45-15:00 ET)", group: "1. NASDAQ NY Session (ET, Auto-DST)" });
param.bool("eod_flatten", true, { label: "Mandatory EOD Flatten (15:50 ET)", group: "1. NASDAQ NY Session (ET, Auto-DST)" });
param.number("min_adx", 20.0, { step: 1.0, label: "Min H1 ADX(14) for VWAP Pullback", group: "2. Dual-Engine Strategy (ORB + VWAP)" });
param.number("min_or_rat", 0.35, { step: 0.05, label: "Min OR Height / M15 ATR(14)", group: "2. Dual-Engine Strategy (ORB + VWAP)" });
param.number("max_or_rat", 2.20, { step: 0.10, label: "Max OR Height / M15 ATR(14)", group: "2. Dual-Engine Strategy (ORB + VWAP)" });
param.bool("use_pdh_guard", true, { label: "PDH/PDL Room-to-Run Guard (>= 0.8R)", group: "2. Dual-Engine Strategy (ORB + VWAP)" });
param.number("target_rr", 2.2, { min: 1.2, max: 5.0, step: 0.1, label: "Hard Take Profit (R)", group: "3. Risk & Active Trade Management" });
param.number("risk_pct", 0.5, { min: 0.1, max: 2.0, step: 0.1, label: "Risk % Equity", group: "3. Risk & Active Trade Management" });
param.int("max_trades_d", 2, { min: 1, max: 6, label: "Max Trades Per NY Session", group: "3. Risk & Active Trade Management" });
param.int("max_loss_stk", 2, { min: 1, max: 5, label: "Consecutive-Loss Daily Lockout", group: "3. Risk & Active Trade Management" });
param.int("loss_cool_b", 3, { min: 0, max: 12, label: "Post-Loss Cooldown (M5 Bars, 3=15m)", group: "3. Risk & Active Trade Management" });
param.number("be_trig_r", 1.0, { step: 0.1, label: "Breakeven & Partial Trigger (R)", group: "3. Risk & Active Trade Management" });
param.number("be_lock_r", 0.10, { step: 0.05, label: "Breakeven Lock Buffer (R)", group: "3. Risk & Active Trade Management" });
param.bool("use_partial", true, { label: "Take 50% Partial Profit at +1R", group: "3. Risk & Active Trade Management" });
param.number("trail_start", 1.2, { step: 0.1, label: "Start Chandelier + EMA9 Runner Trail (R)", group: "3. Risk & Active Trade Management" });
param.bool("fail_orb_stp", true, { label: "Failed-ORB Time Stop (30m < +0.4R)", group: "3. Risk & Active Trade Management" });
param.bool("exit_m15_flp", true, { label: "Early Exit on M15 Flip (Only < +0.8R)", group: "3. Risk & Active Trade Management" });
market.quote_is_usd();
market.point_value();
input("close", ohlcv.close);
input("h1_candles", candles.cells, { interval: "1h", bars: 300 });
input("m15_candles", candles.cells, { interval: "15m", bars: 300 });
output("session_vwap", line, overlay, { color: "#e040fbcc", width: 2 });
output("or_high_ln", line, overlay, { color: "#29b6f6cc", width: 1 });
output("or_low_ln", line, overlay, { color: "#ff7043cc", width: 1 });
output("m5_ema_20", line, overlay, { color: "#00bcd488", width: 1 });
output("m5_ema_50", line, overlay, { color: "#ff980088", width: 1 });
output("active_sl", line, overlay, { color: "#f23645", width: 2 });
output("hard_tp", line, overlay, { color: "#00e676", width: 2 });
output("long_y", none, overlay);
output("short_y", none, overlay);
output("long_on", none, overlay);
output("short_on", none, overlay);
output("long_text_y", none, overlay);
output("short_text_y", none, overlay);
render.shape("buy_mark", { output: "long_y", shape: "triangle_up", where: "long_on", location: "below_bar", color: "#00e676", width: 10 });
render.shape("sell_mark", { output: "short_y", shape: "triangle_down", where: "short_on", location: "above_bar", color: "#f23645", width: 10 });
string("buy_text", { max_bytes: 3 });
string("sell_text", { max_bytes: 4 });
render.text("buy_label", { y: "long_text_y", text: "buy_text", color: "#00e676", size: 10 });
render.text("sell_label", { y: "short_text_y", text: "sell_text", color: "#f23645", size: 10 });
let orMins: i32 = 15;
let useSession: bool = true;
let eodFlatten: bool = true;
let minAdx: f64 = 20.0;
let minOrRat: f64 = 0.35;
let maxOrRat: f64 = 2.20;
let usePdhGuard: bool = true;
let targetRR: f64 = 2.2;
let riskPct: f64 = 0.5;
let maxTradesDay: i32 = 2;
let maxLossStreak: i32 = 2;
let lossCoolBars: i32 = 3;
let beTrigR: f64 = 1.0;
let beLockR: f64 = 0.10;
let usePartial: bool = true;
let trailStart: f64 = 1.2;
let failOrbStop: bool = true;
let exitM15Flp: bool = true;
let quoteUsd: bool = false;
let pointValue: f64 = 0.0;
let h1Ema50 = new Ema(50);
let h1Dmi = new Dmi(14, 14);
let m15Ema20 = new Ema(20);
let m15Ema50 = new Ema(50);
let m15Atr = new Atr(14);
const h1CloseHist = new History(8);
const h1Ema50Hist = new History(8);
const h1AdxHist = new History(8);
const m15CloseHist = new History(8);
const m15Ema20Hist = new History(8);
const m15Ema50Hist = new History(8);
const m15AtrHist = new History(8);
let m5Ema9 = new Ema(9);
let m5Ema20 = new Ema(20);
let m5Ema50 = new Ema(50);
let m5Rsi = new Rsi(14);
let m5Atr = new Atr(14);
let swingLow = new Lowest(8);
let swingHigh = new Highest(8);
let trailHigh5 = new Highest(5);
let trailLow5 = new Lowest(5);
const openHist = new History(8);
const closeHist = new History(8);
const highHist = new History(8);
const lowHist = new History(8);
const ema20Hist = new History(4);
const atrHist = new History(4);
const rsiHist = new History(4);
const bufSlAtr: f64 = 0.35;
const orbMinSlAtr: f64 = 1.20;
const orbMaxSlAtr: f64 = 2.50;
const pbMinSlAtr: f64 = 1.40;
const pbMaxSlAtr: f64 = 2.80;
const trailMult: f64 = 1.25;
let curNyDay: i32 = -1;
let curDayHigh: f64 = NaN;
let curDayLow: f64 = NaN;
let prevDayHigh: f64 = NaN;
let prevDayLow: f64 = NaN;
let vwapSum: f64 = 0.0;
let vwapCount: f64 = 0.0;
let sessionVwap: f64 = NaN;
let orHigh: f64 = NaN;
let orLow: f64 = NaN;
let orMid: f64 = NaN;
let orBarCount: i32 = 0;
let postOrBars: i32 = 0;
let tradesToday: i32 = 0;
let consecLosses: i32 = 0;
let prevPos: f64 = 0.0;
let entryEquity: f64 = 0.0;
let cooldownLeft: i32 = 0;
let barsInTrade: i32 = 0;
let isOrbTrade: bool = false;
let entryPx: f64 = NaN;
let initR: f64 = NaN;
let activeSL: f64 = NaN;
let hardTP: f64 = NaN;
let beDone: bool = false;
let partialSent: bool = false;
function pineGt(a: f64, b: f64): bool { return !isNaN(a) && !isNaN(b) && a - b > 1e-10; }
function pineLt(a: f64, b: f64): bool { return !isNaN(a) && !isNaN(b) && b - a > 1e-10; }
function pineGe(a: f64, b: f64): bool { return !isNaN(a) && !isNaN(b) && a - b >= -1e-10; }
function pineLe(a: f64, b: f64): bool { return !isNaN(a) && !isNaN(b) && b - a >= -1e-10; }
function daysFromCivil(y: i32, m: i32, d: i32): i32 {
  const yr: i32 = m <= 2 ? y - 1 : y;
  const era: i32 = (yr >= 0 ? yr : yr - 399) / 400;
  const yoe: i32 = yr - era * 400;
  const mp: i32 = m + (m > 2 ? -3 : 9);
  const doy: i32 = (153 * mp + 2) / 5 + d - 1;
  const doe: i32 = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + doe - 719468;
}
function nthSundayDays(y: i32, m: i32, n: i32): i32 {
  const firstDays: i32 = daysFromCivil(y, m, 1);
  const firstDow: i32 = ((firstDays + 4) % 7 + 7) % 7;
  const daysToSun: i32 = (7 - firstDow) % 7;
  return firstDays + daysToSun + (n - 1) * 7;
}
function isUsEasternDst(sec: f64): bool {
  const z: i32 = i32(Math.floor(sec / 86400.0)) + 719468;
  const era: i32 = (z >= 0 ? z : z - 146096) / 146097;
  const doe: i32 = z - era * 146097;
  const yoe: i32 = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
  let yr: i32 = yoe + era * 400;
  const doy: i32 = doe - (365 * yoe + yoe / 4 - yoe / 100);
  const mp: i32 = (5 * doy + 2) / 153;
  const mo: i32 = mp + (mp < 10 ? 3 : -9);
  if (mo <= 2) yr += 1;
  const dstStart: f64 = f64(nthSundayDays(yr, 3, 2)) * 86400.0 + 7.0 * 3600.0;
  const dstEnd: f64 = f64(nthSundayDays(yr, 11, 1)) * 86400.0 + 6.0 * 3600.0;
  return sec >= dstStart && sec < dstEnd;
}
function onStart(): void {
  orMins = i32(p_or_mins());
  useSession = pb_use_session();
  eodFlatten = pb_eod_flatten();
  minAdx = p_min_adx();
  minOrRat = p_min_or_rat();
  maxOrRat = p_max_or_rat();
  usePdhGuard = pb_use_pdh_guard();
  targetRR = p_target_rr();
  riskPct = p_risk_pct();
  maxTradesDay = i32(p_max_trades_d());
  maxLossStreak = i32(p_max_loss_stk());
  lossCoolBars = i32(p_loss_cool_b());
  beTrigR = p_be_trig_r();
  beLockR = p_be_lock_r();
  usePartial = pb_use_partial();
  trailStart = p_trail_start();
  failOrbStop = pb_fail_orb_stp();
  exitM15Flp = pb_exit_m15_flp();
  quoteUsd = i32(p_market_quote_is_usd()) == 1;
  pointValue = p_market_point_value();
  curNyDay = -1;
  curDayHigh = NaN;
  curDayLow = NaN;
  prevDayHigh = NaN;
  prevDayLow = NaN;
  vwapSum = 0.0;
  vwapCount = 0.0;
  sessionVwap = NaN;
  orHigh = NaN;
  orLow = NaN;
  orMid = NaN;
  orBarCount = 0;
  postOrBars = 0;
  tradesToday = 0;
  consecLosses = 0;
  prevPos = 0.0;
  entryEquity = 0.0;
  cooldownLeft = 0;
  barsInTrade = 0;
  isOrbTrade = false;
  entryPx = NaN;
  initR = NaN;
  activeSL = NaN;
  hardTP = NaN;
  beDone = false;
  partialSent = false;
}
function onBar(): void {
  const t = bar.time();
  const o = bar.open();
  const h = bar.high();
  const l = bar.low();
  const c = bar.close();
  openHist.push(o);
  closeHist.push(c);
  highHist.push(h);
  lowHist.push(l);
  const sec: f64 = t > 1e12 ? Math.floor(t / 1000.0) : Math.floor(t);
  const nySec: f64 = sec + (isUsEasternDst(sec) ? -4.0 : -5.0) * 3600.0;
  const nyDay: i32 = i32(Math.floor(nySec / 86400.0));
  const nyDow: i32 = ((nyDay + 4) % 7 + 7) % 7;
  const nyMinOfDay: i32 = i32(Math.floor(nySec - f64(nyDay) * 86400.0)) / 60;
  const orStartMin: i32 = 9 * 60 + 30;
  const orEndMin: i32 = orStartMin + orMins;
  const reqOrBars: i32 = orMins >= 5 ? orMins / 5 : 1;
  if (curNyDay == -1) {
    curNyDay = nyDay;
    curDayHigh = h;
    curDayLow = l;
  } else if (nyDay != curNyDay) {
    prevDayHigh = curDayHigh;
    prevDayLow = curDayLow;
    curNyDay = nyDay;
    curDayHigh = h;
    curDayLow = l;
    vwapSum = 0.0;
    vwapCount = 0.0;
    sessionVwap = NaN;
    orHigh = NaN;
    orLow = NaN;
    orMid = NaN;
    orBarCount = 0;
    postOrBars = 0;
    tradesToday = 0;
    consecLosses = 0;
  } else {
    curDayHigh = Math.max(curDayHigh, h);
    curDayLow = Math.min(curDayLow, l);
  }
  if (nyMinOfDay >= orStartMin) {
    const typical = (h + l + c) / 3.0;
    vwapSum += typical;
    vwapCount += 1.0;
    sessionVwap = vwapSum / vwapCount;
  }
  if (nyMinOfDay >= orStartMin && nyMinOfDay < orEndMin) {
    orHigh = isNaN(orHigh) ? h : Math.max(orHigh, h);
    orLow = isNaN(orLow) ? l : Math.min(orLow, l);
    orMid = (orHigh + orLow) * 0.5;
    orBarCount += 1;
  } else if (nyMinOfDay >= orEndMin && orBarCount >= reqOrBars) {
    postOrBars += 1;
  }
  const h1N = in_h1_candles_cells();
  const h1Cells = in_h1_candles_view();
  for (let i = 0; i + 5 < h1N; i += 6) {
    const hh = h1Cells[i + 2];
    const hl = h1Cells[i + 3];
    const hc = h1Cells[i + 4];
    const e50 = h1Ema50.update(hc);
    const adx = h1Dmi.update(hh, hl, hc);
    h1CloseHist.push(hc);
    h1Ema50Hist.push(e50);
    h1AdxHist.push(adx);
  }
  const m15N = in_m15_candles_cells();
  const m15Cells = in_m15_candles_view();
  for (let j = 0; j + 5 < m15N; j += 6) {
    const mh = m15Cells[j + 2];
    const ml = m15Cells[j + 3];
    const mc = m15Cells[j + 4];
    const e20 = m15Ema20.update(mc);
    const e50 = m15Ema50.update(mc);
    const a14 = m15Atr.update(mh, ml, mc);
    m15CloseHist.push(mc);
    m15Ema20Hist.push(e20);
    m15Ema50Hist.push(e50);
    m15AtrHist.push(a14);
  }
  const h1Close = h1CloseHist.latest();
  const h1E50 = h1Ema50Hist.latest();
  const h1E50Prev = h1Ema50Hist.ago(3);
  const h1Adx = h1AdxHist.latest();
  const m15Close = m15CloseHist.latest();
  const m15E20 = m15Ema20Hist.latest();
  const m15E50 = m15Ema50Hist.latest();
  const m15A = m15AtrHist.latest();
  const h1Bull = pineGt(h1Close, h1E50) && pineGt(h1E50, h1E50Prev);
  const h1Bear = pineLt(h1Close, h1E50) && pineLt(h1E50, h1E50Prev);
  const m15Bull = pineGt(m15E20, m15E50) && pineGt(m15Close, m15E50);
  const m15Bear = pineLt(m15E20, m15E50) && pineLt(m15Close, m15E50);
  const e9m = m5Ema9.update(c);
  const e20m = m5Ema20.update(c);
  const e50m = m5Ema50.update(c);
  const rsi = m5Rsi.update(c);
  const atr = m5Atr.update(h, l, c);
  const swLow = swingLow.update(l);
  const swHigh = swingHigh.update(h);
  const chHigh5 = trailHigh5.update(h);
  const chLow5 = trailLow5.update(l);
  ema20Hist.push(e20m);
  atrHist.push(atr);
  rsiHist.push(rsi);
  const prevO = openHist.ago(1);
  const prevC = closeHist.ago(1);
  const prevH = highHist.ago(1);
  const prevL = lowHist.ago(1);
  const rsi1 = rsiHist.ago(1);
  const rsi2 = rsiHist.ago(2);
  const rsi3 = rsiHist.ago(3);
  const e201 = ema20Hist.ago(1);
  const e202 = ema20Hist.ago(2);
  const e203 = ema20Hist.ago(3);
  const rng = h - l;
  const body = Math.abs(c - o);
  const cloc = pineGt(rng, 0.0) ? (c - l) / rng : 0.5;
  const curLo = Math.min(o, c);
  const curHi = Math.max(o, c);
  const prevLo = Math.min(prevO, prevC);
  const prevHi = Math.max(prevO, prevC);
  const effBody = Math.max(body, rng * 0.05);
  const notSpike = pineGt(atr, 0.0) && pineGt(m15A, 0.0) && pineLe(rng, 2.8 * atr);
  const bullEngulf = pineGt(c, o) && pineLe(prevC, prevO) && pineLe(curLo, prevLo) && pineGe(curHi, prevHi) && pineGe(cloc, 0.60);
  const bullPin = pineGe(curLo - l, 1.4 * effBody) && pineGe(cloc, 0.65);
  const bullDisp = pineGt(c, o) && pineGt(c, prevH) && pineGe(body / Math.max(rng, 1e-9), 0.50) && pineGe(cloc, 0.70);
  const bullConf = bullEngulf || bullPin || bullDisp;
  const bearEngulf = pineLt(c, o) && pineGe(prevC, prevO) && pineLe(curLo, prevLo) && pineGe(curHi, prevHi) && pineLe(cloc, 0.40);
  const bearPin = pineGe(h - curHi, 1.4 * effBody) && pineLe(cloc, 0.35);
  const bearDisp = pineLt(c, o) && pineLt(c, prevL) && pineGe(body / Math.max(rng, 1e-9), 0.50) && pineLe(cloc, 0.30);
  const bearConf = bearEngulf || bearPin || bearDisp;
  const isWeekend = nyDow == 0 || nyDow == 6;
  const isEodFlat = eodFlatten && nyMinOfDay >= 15 * 60 + 50;
  const inNyEntry = !useSession || (!isWeekend && nyMinOfDay >= orEndMin && nyMinOfDay < 15 * 60);
  const inOrbWin = !useSession || (!isWeekend && nyMinOfDay >= orEndMin && nyMinOfDay <= 12 * 60);
  const inPbWin = !useSession || (!isWeekend && nyMinOfDay >= 10 * 60 + 15 && nyMinOfDay < 15 * 60);
  const pos = strategy.positionSize();
  const flat = Math.abs(pos) <= 1e-10;
  if (flat && Math.abs(prevPos) > 1e-10) {
    if (strategy.equity() < entryEquity - 1e-6) {
      consecLosses += 1;
      if (lossCoolBars > 0) cooldownLeft = lossCoolBars;
    } else {
      consecLosses = 0;
    }
    barsInTrade = 0;
    isOrbTrade = false;
    entryPx = NaN;
    initR = NaN;
    activeSL = NaN;
    hardTP = NaN;
    beDone = false;
    partialSent = false;
  } else if (cooldownLeft > 0) {
    cooldownLeft -= 1;
  }
  const canTrade = flat && cooldownLeft == 0 && tradesToday < maxTradesDay && consecLosses < maxLossStreak && inNyEntry && notSpike && !isNaN(sessionVwap);
  const orReady = orBarCount >= reqOrBars && !isNaN(orHigh) && !isNaN(orLow) && pineGt(m15A, 0.0);
  const orRatio = orReady ? (orHigh - orLow) / m15A : 0.0;
  const orVolOk = orReady && pineGe(orRatio, minOrRat) && pineLe(orRatio, maxOrRat);
  const orbBuf = 0.05 * atr;
  const orbTol = 0.35 * atr;
  const maxChase = 1.25 * atr;
  const priorLimit = postOrBars - 1 < 6 ? postOrBars - 1 : 6;
  let priorBrokeUp: bool = false;
  let priorBrokeDn: bool = false;
  for (let k = 1; k <= priorLimit; k += 1) {
    const pc = closeHist.ago(k);
    if (pineGt(pc, orHigh + orbBuf)) priorBrokeUp = true;
    if (pineLt(pc, orLow - orbBuf)) priorBrokeDn = true;
  }
  const orbLongCtx = canTrade && inOrbWin && orVolOk && !m15Bear && !(h1Bear && m15Bear) && pineGt(c, orHigh + orbBuf) && pineGt(c, sessionVwap) && pineLe(c - orHigh, maxChase);
  const orbShortCtx = canTrade && inOrbWin && orVolOk && !m15Bull && !(h1Bull && m15Bull) && pineLt(c, orLow - orbBuf) && pineLt(c, sessionVwap) && pineLe(orLow - c, maxChase);
  const orbLongRetest = priorBrokeUp && bullConf && pineGt(c, orMid) && (pineLe(l, orHigh + orbTol) || pineLe(l, sessionVwap + orbTol) || pineLe(prevL, orHigh + orbTol));
  const orbLongDisp = pineLe(prevC, orHigh + orbBuf) && pineGt(c, o) && pineGe(body / Math.max(rng, 1e-9), 0.62) && pineGe(cloc, 0.78);
  const orbLongRaw = orbLongCtx && (orbLongRetest || orbLongDisp);
  const orbShortRetest = priorBrokeDn && bearConf && pineLt(c, orMid) && (pineGe(h, orLow - orbTol) || pineGe(h, sessionVwap - orbTol) || pineGe(prevH, orLow - orbTol));
  const orbShortDisp = pineGe(prevC, orLow - orbBuf) && pineLt(c, o) && pineGe(body / Math.max(rng, 1e-9), 0.62) && pineLe(cloc, 0.22);
  const orbShortRaw = orbShortCtx && (orbShortRetest || orbShortDisp);
  const pbTol = 0.40 * atr;
  const minRsi4 = Math.min(rsi, Math.min(rsi1, Math.min(rsi2, rsi3)));
  const maxRsi4 = Math.max(rsi, Math.max(rsi1, Math.max(rsi2, rsi3)));
  const pbLongTouch = pineLe(l, Math.max(sessionVwap, e20m) + pbTol) || pineLe(prevL, Math.max(sessionVwap, e201) + pbTol) || pineLe(lowHist.ago(2), Math.max(sessionVwap, e202) + pbTol) || pineLe(lowHist.ago(3), Math.max(sessionVwap, e203) + pbTol);
  const pbShortTouch = pineGe(h, Math.min(sessionVwap, e20m) - pbTol) || pineGe(prevH, Math.min(sessionVwap, e201) - pbTol) || pineGe(highHist.ago(2), Math.min(sessionVwap, e202) - pbTol) || pineGe(highHist.ago(3), Math.min(sessionVwap, e203) - pbTol);
  const pbLongRsi = pineLe(minRsi4, 48.0) && pineGt(rsi, rsi1) && pineGe(rsi, 42.0) && pineLe(rsi, 68.0);
  const pbShortRsi = pineGe(maxRsi4, 52.0) && pineLt(rsi, rsi1) && pineGe(rsi, 32.0) && pineLe(rsi, 58.0);
  const pbLongRaw = canTrade && !orbLongRaw && inPbWin && h1Bull && m15Bull && pineGe(h1Adx, minAdx) && pineGt(e20m, e50m) && pineGt(e20m, e201) && pineGt(c, sessionVwap) && pineGe(c, e50m - 0.50 * atr) && pbLongTouch && pbLongRsi && bullConf;
  const pbShortRaw = canTrade && !orbShortRaw && inPbWin && h1Bear && m15Bear && pineGe(h1Adx, minAdx) && pineLt(e20m, e50m) && pineLt(e20m, e201) && pineLt(c, sessionVwap) && pineLe(c, e50m + 0.50 * atr) && pbShortTouch && pbShortRsi && bearConf;
  const orbLongSl = Math.max(orbMinSlAtr * atr, Math.min((c - Math.min(orMid, Math.min(l, prevL))) + bufSlAtr * atr, orbMaxSlAtr * atr));
  const orbShortSl = Math.max(orbMinSlAtr * atr, Math.min((Math.max(orMid, Math.max(h, prevH)) - c) + bufSlAtr * atr, orbMaxSlAtr * atr));
  const pbLongSl = Math.max(pbMinSlAtr * atr, Math.min((c - swLow) + bufSlAtr * atr, pbMaxSlAtr * atr));
  const pbShortSl = Math.max(pbMinSlAtr * atr, Math.min((swHigh - c) + bufSlAtr * atr, pbMaxSlAtr * atr));
  const candLongSl = orbLongRaw ? orbLongSl : pbLongSl;
  const candShortSl = orbShortRaw ? orbShortSl : pbShortSl;
  const pdhRoomOk = !usePdhGuard || isNaN(prevDayHigh) || pineGe(c, prevDayHigh) || pineGe(prevDayHigh - c, 0.80 * candLongSl);
  const pdlRoomOk = !usePdhGuard || isNaN(prevDayLow) || pineLe(c, prevDayLow) || pineGe(c - prevDayLow, 0.80 * candShortSl);
  const longSignal = (orbLongRaw || pbLongRaw) && pdhRoomOk;
  const shortSignal = !longSignal && (orbShortRaw || pbShortRaw) && pdlRoomOk;
  if (longSignal) {
    const slDist = candLongSl;
    const eq = strategy.equity();
    const maxQty = (eq * 2.0) / Math.max(c, 1e-9);
    const rawQty = quoteUsd && pineGt(pointValue, 0.0) ? (eq * (riskPct / 100.0)) / (slDist * pointValue) : (eq * 0.10) / Math.max(c, 1e-9);
    const qtyCalc = Math.max(0.01, Math.min(rawQty, maxQty));
    entryEquity = eq;
    entryPx = c;
    initR = slDist;
    activeSL = c - slDist;
    hardTP = c + slDist * targetRR;
    beDone = false;
    partialSent = false;
    barsInTrade = 0;
    isOrbTrade = orbLongRaw;
    tradesToday += 1;
    strategy.long("Long").qty(qtyCalc).send();
    if (usePartial) {
      strategy.exit("Long Partial").from("Long").qtyPercent(50.0).limit(entryPx + initR * beTrigR).stop(activeSL).send();
      partialSent = true;
    }
    strategy.exit("Long Exit").from("Long").stop(activeSL).limit(hardTP).send();
  }
  if (shortSignal) {
    const slDist = candShortSl;
    const eq = strategy.equity();
    const maxQty = (eq * 2.0) / Math.max(c, 1e-9);
    const rawQty = quoteUsd && pineGt(pointValue, 0.0) ? (eq * (riskPct / 100.0)) / (slDist * pointValue) : (eq * 0.10) / Math.max(c, 1e-9);
    const qtyCalc = Math.max(0.01, Math.min(rawQty, maxQty));
    entryEquity = eq;
    entryPx = c;
    initR = slDist;
    activeSL = c + slDist;
    hardTP = c - slDist * targetRR;
    beDone = false;
    partialSent = false;
    barsInTrade = 0;
    isOrbTrade = orbShortRaw;
    tradesToday += 1;
    strategy.short("Short").qty(qtyCalc).send();
    if (usePartial) {
      strategy.exit("Short Partial").from("Short").qtyPercent(50.0).limit(entryPx - initR * beTrigR).stop(activeSL).send();
      partialSent = true;
    }
    strategy.exit("Short Exit").from("Short").stop(activeSL).limit(hardTP).send();
  }
  if (pos > 0.0 && !isNaN(initR)) {
    barsInTrade += 1;
    const rNow = (c - entryPx) / initR;
    const failedOrb = failOrbStop && isOrbTrade && barsInTrade >= 6 && pineLt(rNow, 0.40) && (pineLt(c, orMid) || pineLt(c, sessionVwap));
    if (isEodFlat || failedOrb) strategy.close("Long");
    else if (exitM15Flp && m15Bear && pineLt(rNow, 0.80)) strategy.close("Long");
    else {
      if (pineGe(h, entryPx + initR * beTrigR) && !beDone) {
        const beSl = entryPx + initR * beLockR;
        activeSL = Math.max(activeSL, beSl);
        beDone = true;
      }
      if (pineGe(rNow, trailStart)) {
        const chSl = Math.max(c, chHigh5) - atr * trailMult;
        const emaSl = e9m - 0.35 * atr;
        const trailSl = Math.max(chSl, emaSl);
        if (pineGt(trailSl, activeSL + 0.15 * atr)) activeSL = trailSl;
      }
      if (usePartial && !beDone && !partialSent) {
        strategy.exit("Long Partial").from("Long").qtyPercent(50.0).limit(entryPx + initR * beTrigR).stop(activeSL).send();
        partialSent = true;
      }
      strategy.exit("Long Exit").from("Long").stop(activeSL).limit(hardTP).send();
    }
  }
  if (pos < 0.0 && !isNaN(initR)) {
    barsInTrade += 1;
    const rNow = (entryPx - c) / initR;
    const failedOrb = failOrbStop && isOrbTrade && barsInTrade >= 6 && pineLt(rNow, 0.40) && (pineGt(c, orMid) || pineGt(c, sessionVwap));
    if (isEodFlat || failedOrb) strategy.close("Short");
    else if (exitM15Flp && m15Bull && pineLt(rNow, 0.80)) strategy.close("Short");
    else {
      if (pineLe(l, entryPx - initR * beTrigR) && !beDone) {
        const beSl = entryPx - initR * beLockR;
        activeSL = Math.min(activeSL, beSl);
        beDone = true;
      }
      if (pineGe(rNow, trailStart)) {
        const chSl = Math.min(c, chLow5) + atr * trailMult;
        const emaSl = e9m + 0.35 * atr;
        const trailSl = Math.min(chSl, emaSl);
        if (pineLt(trailSl, activeSL - 0.15 * atr)) activeSL = trailSl;
      }
      if (usePartial && !beDone && !partialSent) {
        strategy.exit("Short Partial").from("Short").qtyPercent(50.0).limit(entryPx - initR * beTrigR).stop(activeSL).send();
        partialSent = true;
      }
      strategy.exit("Short Exit").from("Short").stop(activeSL).limit(hardTP).send();
    }
  }
  prevPos = pos;
  const showLevels = !flat || longSignal || shortSignal;
  const showOr = orBarCount >= reqOrBars && nyMinOfDay >= orStartMin;
  out_session_vwap(sessionVwap);
  out_or_high_ln(showOr ? orHigh : NaN);
  out_or_low_ln(showOr ? orLow : NaN);
  out_m5_ema_20(e20m);
  out_m5_ema_50(e50m);
  out_active_sl(showLevels ? activeSL : NaN);
  out_hard_tp(showLevels ? hardTP : NaN);
  out_long_on(longSignal ? 1.0 : 0.0);
  out_short_on(shortSignal ? 1.0 : 0.0);
  out_long_y(longSignal ? l : NaN);
  out_short_y(shortSignal ? h : NaN);
  out_long_text_y(longSignal ? l - 0.5 * atr : NaN);
  out_short_text_y(shortSignal ? h + 0.5 * atr : NaN);
  if (longSignal) str_buy_text("BUY");
  if (shortSignal) str_sell_text("SELL");
}
