//@lang=wrun-ts
strategy({ initialCapital: 10000, qtyType: "percentOfEquity", qtyValue: 10, commissionPercent: 0.005, pyramiding: 1 });
param.number("min_adx", 20.0, { step: 1.0, label: "Min H1 ADX(14)", group: "1. Strategy Settings (H1/M15 -> M5)" });
param.number("min_atr_rat", 0.55, { step: 0.05, label: "Min M15 ATR / SMA(ATR,20)", group: "1. Strategy Settings (H1/M15 -> M5)" });
param.bool("use_session", true, { label: "Trade London/NY Only (07:00-17:00 UTC)", group: "1. Strategy Settings (H1/M15 -> M5)" });
param.int("fri_cutoff", 18, { min: 0, max: 23, label: "Friday Entry Cutoff Hour (UTC)", group: "1. Strategy Settings (H1/M15 -> M5)" });
param.bool("use_pdh_guard", true, { label: "PDH/PDL Room-to-Run Guard (>= 0.8R)", group: "1. Strategy Settings (H1/M15 -> M5)" });
param.number("min_sl_atr", 1.5, { min: 0.5, max: 5.0, step: 0.1, label: "Min SL (x M5 ATR, FX=1.3 Gold/BTC=1.8)", group: "2. Asset Profile" });
param.number("max_sl_atr", 2.8, { min: 1.0, max: 8.0, step: 0.1, label: "Max SL (x M5 ATR, FX=2.5 Gold/BTC=3.2)", group: "2. Asset Profile" });
param.number("target_rr", 2.0, { min: 1.0, max: 5.0, step: 0.1, label: "Hard Take Profit (R)", group: "2. Asset Profile" });
param.number("risk_pct", 0.5, { min: 0.1, max: 2.0, step: 0.1, label: "Risk % Equity", group: "3. Active Trade Management" });
param.number("be_trig_r", 1.0, { step: 0.1, label: "Breakeven & Partial Trigger (R)", group: "3. Active Trade Management" });
param.number("be_lock_r", 0.10, { step: 0.05, label: "Breakeven Lock Buffer (R)", group: "3. Active Trade Management" });
param.bool("use_partial", true, { label: "Take 50% Partial Profit at +1R", group: "3. Active Trade Management" });
param.number("trail_start", 1.3, { step: 0.1, label: "Start 5-Bar Chandelier Trail (R)", group: "3. Active Trade Management" });
param.bool("exit_m15_flp", true, { label: "Early Exit on M15 Flip (Only < +0.8R)", group: "3. Active Trade Management" });
param.int("loss_cool_b", 3, { min: 0, max: 12, label: "Post-Loss Cooldown (M5 Bars, 3=15m)", group: "3. Active Trade Management" });
param.bool("fri_flatten", true, { label: "Friday 20:30 UTC Pre-Weekend Flatten", group: "3. Active Trade Management" });
market.quote_is_usd();
market.point_value();
input("close", ohlcv.close);
input("h1_candles", candles.cells, { interval: "1h", bars: 300 });
input("m15_candles", candles.cells, { interval: "15m", bars: 300 });
output("m5_ema_20", line, overlay, { color: "#00bcd4cc", width: 1 });
output("m5_ema_50", line, overlay, { color: "#ff9800cc", width: 2 });
output("prev_day_hi", line, overlay, { color: "#9e9e9e88", width: 1 });
output("prev_day_lo", line, overlay, { color: "#9e9e9e88", width: 1 });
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
let minAdx: f64 = 20.0;
let minAtrRat: f64 = 0.55;
let useSession: bool = true;
let friCutoff: i32 = 18;
let usePdhGuard: bool = true;
let minSlAtr: f64 = 1.5;
let maxSlAtr: f64 = 2.8;
let targetRR: f64 = 2.0;
let riskPct: f64 = 0.5;
let beTrigR: f64 = 1.0;
let beLockR: f64 = 0.10;
let usePartial: bool = true;
let trailStart: f64 = 1.3;
let exitM15Flp: bool = true;
let lossCoolBars: i32 = 3;
let friFlatten: bool = true;
let quoteUsd: bool = false;
let pointValue: f64 = 0.0;
let h1Ema50 = new Ema(50);
let h1Ema200 = new Ema(200);
let h1Dmi = new Dmi(14, 14);
let m15Ema20 = new Ema(20);
let m15Ema50 = new Ema(50);
let m15Atr = new Atr(14);
let m15AtrSma = new Sma(20);
const h1CloseHist = new History(8);
const h1Ema50Hist = new History(8);
const h1Ema200Hist = new History(8);
const h1AdxHist = new History(8);
const h1PdiHist = new History(8);
const h1MdiHist = new History(8);
const m15CloseHist = new History(8);
const m15Ema20Hist = new History(8);
const m15Ema50Hist = new History(8);
const m15AtrHist = new History(8);
const m15AtrAvgHist = new History(8);
let m5Ema20 = new Ema(20);
let m5Ema50 = new Ema(50);
let m5Rsi = new Rsi(14);
let m5Atr = new Atr(14);
let swingLow = new Lowest(8);
let swingHigh = new Highest(8);
let trailHigh5 = new Highest(5);
let trailLow5 = new Lowest(5);
const openHist = new History(4);
const closeHist = new History(4);
const highHist = new History(4);
const lowHist = new History(4);
const ema20Hist = new History(4);
const atrHist = new History(4);
const rsiHist = new History(4);
let clock = new Clock("UTC");
const bufSlAtr: f64 = 0.40;
const trailMult: f64 = 1.35;
let curDayNum: i32 = -1;
let curDayHigh: f64 = NaN;
let curDayLow: f64 = NaN;
let prevDayHigh: f64 = NaN;
let prevDayLow: f64 = NaN;
let prevPos: f64 = 0.0;
let entryEquity: f64 = 0.0;
let cooldownLeft: i32 = 0;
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
function onStart(): void {
  minAdx = p_min_adx();
  minAtrRat = p_min_atr_rat();
  useSession = pb_use_session();
  friCutoff = i32(p_fri_cutoff());
  usePdhGuard = pb_use_pdh_guard();
  minSlAtr = p_min_sl_atr();
  maxSlAtr = p_max_sl_atr();
  targetRR = p_target_rr();
  riskPct = p_risk_pct();
  beTrigR = p_be_trig_r();
  beLockR = p_be_lock_r();
  usePartial = pb_use_partial();
  trailStart = p_trail_start();
  exitM15Flp = pb_exit_m15_flp();
  lossCoolBars = i32(p_loss_cool_b());
  friFlatten = pb_fri_flatten();
  quoteUsd = i32(p_market_quote_is_usd()) == 1;
  pointValue = p_market_point_value();
  clock = new Clock("UTC");
  curDayNum = -1;
  curDayHigh = NaN;
  curDayLow = NaN;
  prevDayHigh = NaN;
  prevDayLow = NaN;
  prevPos = 0.0;
  entryEquity = 0.0;
  cooldownLeft = 0;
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
  clock.update(t);
  const sec: f64 = t > 1e12 ? Math.floor(t / 1000.0) : Math.floor(t);
  const dayNum: i32 = i32(Math.floor(sec / 86400.0));
  if (curDayNum == -1) {
    curDayNum = dayNum;
    curDayHigh = h;
    curDayLow = l;
  } else if (dayNum != curDayNum) {
    prevDayHigh = curDayHigh;
    prevDayLow = curDayLow;
    curDayNum = dayNum;
    curDayHigh = h;
    curDayLow = l;
  } else {
    curDayHigh = Math.max(curDayHigh, h);
    curDayLow = Math.min(curDayLow, l);
  }
  const h1N = in_h1_candles_cells();
  const h1Cells = in_h1_candles_view();
  for (let i = 0; i + 5 < h1N; i += 6) {
    const hh = h1Cells[i + 2];
    const hl = h1Cells[i + 3];
    const hc = h1Cells[i + 4];
    const e50 = h1Ema50.update(hc);
    const e200 = h1Ema200.update(hc);
    const adx = h1Dmi.update(hh, hl, hc);
    h1CloseHist.push(hc);
    h1Ema50Hist.push(e50);
    h1Ema200Hist.push(e200);
    h1AdxHist.push(adx);
    h1PdiHist.push(h1Dmi.plusDi);
    h1MdiHist.push(h1Dmi.minusDi);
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
    const aAvg = m15AtrSma.update(a14);
    m15CloseHist.push(mc);
    m15Ema20Hist.push(e20);
    m15Ema50Hist.push(e50);
    m15AtrHist.push(a14);
    m15AtrAvgHist.push(aAvg);
  }
  const h1Close = h1CloseHist.latest();
  const h1E50 = h1Ema50Hist.latest();
  const h1E50Prev = h1Ema50Hist.ago(3);
  const h1E200 = h1Ema200Hist.latest();
  const h1Adx = h1AdxHist.latest();
  const h1Pdi = h1PdiHist.latest();
  const h1Mdi = h1MdiHist.latest();
  const m15Close = m15CloseHist.latest();
  const m15E20 = m15Ema20Hist.latest();
  const m15E50 = m15Ema50Hist.latest();
  const m15A = m15AtrHist.latest();
  const m15AAvg = m15AtrAvgHist.latest();
  const h1Bull = pineGt(h1Close, h1E50) && pineGt(h1E50, h1E200) && pineGt(h1E50, h1E50Prev) && pineGe(h1Adx, minAdx) && pineGt(h1Pdi, h1Mdi);
  const h1Bear = pineLt(h1Close, h1E50) && pineLt(h1E50, h1E200) && pineLt(h1E50, h1E50Prev) && pineGe(h1Adx, minAdx) && pineGt(h1Mdi, h1Pdi);
  const m15Bull = pineGt(m15E20, m15E50) && pineGt(m15Close, m15E50);
  const m15Bear = pineLt(m15E20, m15E50) && pineLt(m15Close, m15E50);
  const m15VolOk = pineGt(m15AAvg, 0.0) && pineGe(m15A / m15AAvg, minAtrRat);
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
  const atr1 = atrHist.ago(1);
  const atr2 = atrHist.ago(2);
  const atr3 = atrHist.ago(3);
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
  const notSpike = pineGt(atr, 0.0) && pineLe(rng, 2.8 * atr);
  const m5BullAlign = pineGt(e20m, e50m) && pineGt(e20m, e201);
  const m5BearAlign = pineLt(e20m, e50m) && pineLt(e20m, e201);
  const bullTouch = pineLe(l, e20m + 0.35 * atr) || pineLe(prevL, e201 + 0.35 * atr1) || pineLe(lowHist.ago(2), e202 + 0.35 * atr2) || pineLe(lowHist.ago(3), e203 + 0.35 * atr3);
  const bearTouch = pineGe(h, e20m - 0.35 * atr) || pineGe(prevH, e201 - 0.35 * atr1) || pineGe(highHist.ago(2), e202 - 0.35 * atr2) || pineGe(highHist.ago(3), e203 - 0.35 * atr3);
  const bullIntact = pineGe(c, e50m - 0.50 * atr);
  const bearIntact = pineLe(c, e50m + 0.50 * atr);
  const minRsi4 = Math.min(rsi, Math.min(rsi1, Math.min(rsi2, rsi3)));
  const maxRsi4 = Math.max(rsi, Math.max(rsi1, Math.max(rsi2, rsi3)));
  const bullRsiOk = pineLe(minRsi4, 48.0) && pineGt(rsi, rsi1) && pineGe(rsi, 42.0) && pineLe(rsi, 68.0);
  const bearRsiOk = pineGe(maxRsi4, 52.0) && pineLt(rsi, rsi1) && pineGe(rsi, 32.0) && pineLe(rsi, 58.0);
  const bullEngulf = pineGt(c, o) && pineLe(prevC, prevO) && pineLe(curLo, prevLo) && pineGe(curHi, prevHi) && pineGe(cloc, 0.60);
  const bullPin = pineGe(curLo - l, 1.4 * effBody) && pineGe(cloc, 0.65);
  const bullDisp = pineGt(c, o) && pineGt(c, prevH) && pineGe(body / Math.max(rng, 1e-9), 0.50) && pineGe(cloc, 0.70);
  const bullConf = bullEngulf || bullPin || bullDisp;
  const bearEngulf = pineLt(c, o) && pineGe(prevC, prevO) && pineLe(curLo, prevLo) && pineGe(curHi, prevHi) && pineLe(cloc, 0.40);
  const bearPin = pineGe(h - curHi, 1.4 * effBody) && pineLe(cloc, 0.35);
  const bearDisp = pineLt(c, o) && pineLt(c, prevL) && pineGe(body / Math.max(rng, 1e-9), 0.50) && pineLe(cloc, 0.30);
  const bearConf = bearEngulf || bearPin || bearDisp;
  const dow = clock.dayOfWeek();
  const utcHour = clock.hour();
  const utcMin = clock.minute();
  const isWeekend = dow == dayofweek.SATURDAY || dow == dayofweek.SUNDAY;
  const isFriCut = dow == dayofweek.FRIDAY && utcHour >= friCutoff;
  const isFriFlat = friFlatten && dow == dayofweek.FRIDAY && (utcHour > 20 || (utcHour == 20 && utcMin >= 30));
  const inSession = !useSession || (!isWeekend && !isFriCut && utcHour >= 7 && utcHour < 17);
  const pos = strategy.positionSize();
  const flat = Math.abs(pos) <= 1e-10;
  if (flat && Math.abs(prevPos) > 1e-10) {
    if (strategy.equity() < entryEquity - 1e-6 && lossCoolBars > 0) cooldownLeft = lossCoolBars;
    entryPx = NaN;
    initR = NaN;
    activeSL = NaN;
    hardTP = NaN;
    beDone = false;
    partialSent = false;
  } else if (cooldownLeft > 0) {
    cooldownLeft -= 1;
  }
  const candLongSlDist = Math.max(minSlAtr * atr, Math.min((c - swLow) + bufSlAtr * atr, maxSlAtr * atr));
  const candShortSlDist = Math.max(minSlAtr * atr, Math.min((swHigh - c) + bufSlAtr * atr, maxSlAtr * atr));
  const pdhRoomOk = !usePdhGuard || isNaN(prevDayHigh) || pineGe(c, prevDayHigh) || pineGe(prevDayHigh - c, 0.80 * candLongSlDist);
  const pdlRoomOk = !usePdhGuard || isNaN(prevDayLow) || pineLe(c, prevDayLow) || pineGe(c - prevDayLow, 0.80 * candShortSlDist);
  const longSignal = flat && cooldownLeft == 0 && inSession && notSpike && m15VolOk && h1Bull && m15Bull && m5BullAlign && bullTouch && bullIntact && bullRsiOk && bullConf && pdhRoomOk;
  const shortSignal = flat && cooldownLeft == 0 && inSession && notSpike && m15VolOk && h1Bear && m15Bear && m5BearAlign && bearTouch && bearIntact && bearRsiOk && bearConf && pdlRoomOk;
  if (longSignal) {
    const slDist = candLongSlDist;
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
    strategy.long("Long").qty(qtyCalc).send();
    if (usePartial) {
      strategy.exit("Long Partial").from("Long").qtyPercent(50.0).limit(entryPx + initR * beTrigR).stop(activeSL).send();
      partialSent = true;
    }
    strategy.exit("Long Exit").from("Long").stop(activeSL).limit(hardTP).send();
  }
  if (shortSignal) {
    const slDist = candShortSlDist;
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
    strategy.short("Short").qty(qtyCalc).send();
    if (usePartial) {
      strategy.exit("Short Partial").from("Short").qtyPercent(50.0).limit(entryPx - initR * beTrigR).stop(activeSL).send();
      partialSent = true;
    }
    strategy.exit("Short Exit").from("Short").stop(activeSL).limit(hardTP).send();
  }
  if (pos > 0.0 && !isNaN(initR)) {
    const rNow = (c - entryPx) / initR;
    if (isFriFlat) strategy.close("Long");
    else if (exitM15Flp && m15Bear && pineLt(rNow, 0.80)) strategy.close("Long");
    else {
      if (pineGe(h, entryPx + initR * beTrigR) && !beDone) {
        const beSl = entryPx + initR * beLockR;
        activeSL = Math.max(activeSL, beSl);
        beDone = true;
      }
      if (pineGe(rNow, trailStart)) {
        const anchor = Math.max(c, chHigh5);
        const trailSl = anchor - atr * trailMult;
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
    const rNow = (entryPx - c) / initR;
    if (isFriFlat) strategy.close("Short");
    else if (exitM15Flp && m15Bull && pineLt(rNow, 0.80)) strategy.close("Short");
    else {
      if (pineLe(l, entryPx - initR * beTrigR) && !beDone) {
        const beSl = entryPx - initR * beLockR;
        activeSL = Math.min(activeSL, beSl);
        beDone = true;
      }
      if (pineGe(rNow, trailStart)) {
        const anchor = Math.min(c, chLow5);
        const trailSl = anchor + atr * trailMult;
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
  out_m5_ema_20(e20m);
  out_m5_ema_50(e50m);
  out_prev_day_hi(prevDayHigh);
  out_prev_day_lo(prevDayLow);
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
