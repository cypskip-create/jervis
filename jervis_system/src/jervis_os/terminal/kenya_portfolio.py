"""Kenyan Stocks Portfolio Tracker, Simply Wall St Snowflake, Benchmark & Discovery Engine.

Combines institutional portfolio analytics from Simply Wall St, Interactive Brokers
PortfolioAnalyst, Fidelity, Sharesight, Snowball Analytics, DivTracker, Stock Events,
and Morningstar X-Ray, calibrated specifically for the Nairobi Securities Exchange (NSE):

  - Persistent SQLite holdings & multi-lot BUY / SELL / DIVIDEND transaction ledger
  - Automatic live price tracking via MarketDataHub + exact 2026 CMA/NSE/CDSC fees
  - Simply Wall St 5-Axis × 6 Checks = 30-Check Snowflake (per stock & whole portfolio)
  - One Portfolio Fair Value (Valuations Tab) + Margin of Safety %
  - True Return Math: Capital Gain, Realized P&L, Net Dividends, Total Return,
    Time-Weighted Return (TWR %), and Money-Weighted Return (XIRR %)
  - Multi-Benchmark Comparison Charts: Kenya Market (NASI), NSE 20, S&P 500 (SPX500),
    NASDAQ-100 (NAS100), and CBK 364-Day T-Bill (7.65% Net) across 1M/3M/6M/YTD/1Y/ALL
  - Institutional Risk Metrics: Portfolio Beta, Volatility, Sharpe, Sortino, Max Drawdown,
    Alpha, Upside/Downside Capture, HHI Diversification Score, Concentration Alerts & Rebalancer
  - Deep Dividend Tracker: Gross/Net Annual Income (5% Res / 15% Non-Res WHT), Yield on Cost
    (YoC), 12-Month NSE Dividend Calendar, Contributors Breakdown, Safety Checks & Income Goal
  - Holdings-Specific Live News & Corporate Actions Feed
  - Stock Discovery & Opportunity Radar ("What to Buy Next" — Undervalued, High-Growth,
    Sector-Gap Diversifiers, and Dividend-Calendar Boosters)
"""

from __future__ import annotations

import math
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..domain.models import utc_now_iso
from ..storage.sqlite_safe import connect_sqlite
from .kenya_stocks import KENYA_MACRO_BENCHMARKS, _NSE_COMPANY_PROFILES

if TYPE_CHECKING:
    from .kenya_stocks import KenyaStocksResearchEngine
    from .market_hub import MarketDataHub

# Realistic NSE Kenya dividend payout calendar: symbol -> list of (month_1_to_12, share_of_annual_dps, label)
_NSE_DIVIDEND_MONTHS: dict[str, list[tuple[int, float, str]]] = {
    "SCOM": [(3, 0.425, "Interim"), (9, 0.575, "Final")],
    "EQTY": [(5, 1.00, "Final")],
    "KCB": [(5, 0.70, "Final/Special"), (11, 0.30, "Interim")],
    "EABL": [(4, 0.35, "Interim"), (10, 0.65, "Final")],
    "COOP": [(5, 0.60, "Final"), (12, 0.40, "Interim")],
    "ABSA": [(5, 0.85, "Final"), (10, 0.15, "Interim")],
    "SCBK": [(5, 0.74, "Final"), (10, 0.26, "Interim")],
    "NCBA": [(5, 0.60, "Final"), (10, 0.40, "Interim")],
    "BAT": [(5, 0.80, "Final"), (9, 0.20, "Interim")],
    "SBIC": [(5, 0.90, "Final"), (10, 0.10, "Interim")],
    "KEGN": [(12, 1.00, "Final")],
    "KPLC": [(12, 1.00, "Final")],
    "DTK": [(6, 1.00, "Final")],
    "IMH": [(5, 0.55, "Final"), (12, 0.45, "Interim")],
    "BKG": [(6, 1.00, "Final")],
    "JUB": [(6, 0.85, "Final"), (10, 0.15, "Interim")],
    "BAMB": [(6, 1.00, "Final")],
    "CARB": [(12, 1.00, "Final")],
    "TOTL": [(7, 1.00, "Final")],
    "CTUM": [(12, 1.00, "Final/Special")],
    "NMG": [(6, 1.00, "Final")],
    "BRIT": [(7, 1.00, "Final")],
    "CIC": [(6, 1.00, "Final")],
    "KNRE": [(7, 1.00, "Final")],
    "NSE": [(6, 1.00, "Final")],
}

_MONTH_LABELS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

_BENCHMARKS: dict[str, dict[str, Any]] = {
    "NASI": {"symbol": "NASI", "label": "Kenya Market (NASI)", "type": "index", "annual_drift_pct": 18.5, "annual_vol_pct": 15.0},
    "NSE20": {"symbol": "NSE20", "label": "NSE 20 Blue Chips", "type": "index", "annual_drift_pct": 14.0, "annual_vol_pct": 14.5},
    "SPX500": {"symbol": "SPX500", "label": "S&P 500 (US)", "type": "index", "annual_drift_pct": 12.5, "annual_vol_pct": 15.5},
    "NAS100": {"symbol": "NAS100", "label": "NASDAQ-100 (US Tech)", "type": "index", "annual_drift_pct": 16.5, "annual_vol_pct": 21.0},
    "TBILL364": {"symbol": "TBILL364", "label": "CBK 364d T-Bill (7.65% Net)", "type": "fixed", "annual_drift_pct": 7.65, "annual_vol_pct": 0.0},
}

_RANGE_DAYS: dict[str, int] = {
    "1M": 22,
    "3M": 63,
    "6M": 126,
    "YTD": 180,
    "1Y": 252,
    "ALL": 252,
}


def _safe_float(v: Any, default: float = 0.0) -> float:
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except Exception:
        return default


def _parse_iso_date(raw: str | None) -> datetime:
    if raw:
        for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
            try:
                return datetime.strptime(raw.strip()[:19], fmt).replace(tzinfo=UTC)
            except Exception:
                continue
    return datetime.now(UTC) - timedelta(days=180)


def compute_stock_snowflake(company: dict[str, Any]) -> dict[str, Any]:
    """Simply Wall St 5-Axis × 6 Checks = 30-Check Snowflake Model calibrated for Kenya NSE."""
    r = company.get("ratios") or {}
    fv = company.get("fair_value") or {}
    bs = company.get("balance_sheet") or {}
    bk = company.get("bank_kpis")
    mh = company.get("multi_horizon") or []
    h5 = next((x for x in mh if x.get("years") == 5.0), None)
    is_bank = company.get("model_type") == "bank"
    is_insurer = company.get("model_type") == "insurer"
    hist = company.get("history") or []

    def _chk(label: str, passed: bool, detail: str) -> dict[str, Any]:
        return {"label": label, "passed": bool(passed), "detail": detail}

    # 1. VALUE (6 checks)
    mos = _safe_float(fv.get("margin_of_safety_pct"))
    pe = r.get("ttm_pe")
    fpe = r.get("forward_pe")
    pb = r.get("pb_ratio")
    peg = r.get("peg_ratio")
    sector_pe_cap = 7.5 if (is_bank or is_insurer) else 15.0
    val_checks = [
        _chk("Below Fair Value (MoS ≥10%)", mos >= 10.0, f"MoS {mos:+.1f}% vs FV KES {fv.get('composite_kes', 0)}"),
        _chk("Deep Value (MoS ≥20%)", mos >= 20.0, f"Buy Zone ≤ KES {fv.get('buy_zone_kes', 0)}"),
        _chk("Good P/E vs NSE Sector", pe is not None and 0 < pe <= sector_pe_cap, f"TTM P/E {pe or 'N/A'}x (cap {sector_pe_cap}x)"),
        _chk("Forward P/E Improving", pe is not None and fpe is not None and fpe < pe, f"Fwd P/E {fpe or 'N/A'}x vs {pe or 'N/A'}x"),
        _chk("Attractive Price-to-Book", pb is not None and pb <= (1.4 if is_bank else 3.5), f"P/B {pb or 'N/A'}x"),
        _chk("Growth at Fair Price (PEG ≤1.2)", peg is not None and 0 < peg <= 1.2, f"PEG {peg or 'N/A'}"),
    ]

    # 2. FUTURE GROWTH (6 checks)
    ntm_eps = _safe_float(r.get("next_year_eps_growth_pct"))
    ntm_rev = _safe_float(r.get("next_year_rev_growth_pct"))
    stack2_eps = _safe_float(r.get("two_year_stack_eps_growth_pct"))
    roe = _safe_float(r.get("roe_pct"))
    cagr5 = _safe_float((h5 or {}).get("base", {}).get("total_cagr_pct"))
    fut_checks = [
        _chk("Forecast EPS Growth > 8%", ntm_eps >= 8.0, f"NTM EPS {ntm_eps:+.1f}%"),
        _chk("Forecast Revenue Growth > 6%", ntm_rev >= 6.0, f"NTM Rev {ntm_rev:+.1f}%"),
        _chk("Earnings Beat T-Bill Hurdle (>7.65%)", ntm_eps > KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"], f"{ntm_eps:.1f}% vs 7.65% net T-Bill"),
        _chk("2-Year Stacked EPS > 15%", stack2_eps >= 15.0, f"2Y Stack {stack2_eps:+.1f}%"),
        _chk("High Return on Equity (≥15%)", roe >= 15.0, f"ROE {roe:.1f}%"),
        _chk("5Y Projected Total CAGR ≥12%", cagr5 >= 12.0, f"5Y Base CAGR {cagr5:+.1f}%"),
    ]

    # 3. PAST PERFORMANCE (6 checks)
    ttm_eps_g = _safe_float(r.get("ttm_eps_growth_pct"))
    ttm_rev_g = _safe_float(r.get("ttm_rev_growth_pct"))
    cagr3_eps = _safe_float(r.get("eps_cagr_3y_pct"))
    cagr3_rev = _safe_float(r.get("rev_cagr_3y_pct"))
    nm = _safe_float(r.get("net_margin_pct"))
    past_checks = [
        _chk("Positive Trailing EPS Growth", ttm_eps_g > 0.0, f"TTM EPS {ttm_eps_g:+.1f}%"),
        _chk("Positive Trailing Revenue Growth", ttm_rev_g > 0.0, f"TTM Rev {ttm_rev_g:+.1f}%"),
        _chk("3-Year EPS Compounding", cagr3_eps >= 5.0, f"3Y EPS CAGR {cagr3_eps:+.1f}%"),
        _chk("3-Year Revenue Expansion", cagr3_rev >= 4.0, f"3Y Rev CAGR {cagr3_rev:+.1f}%"),
        _chk("Strong Net Profit Margin", nm >= (22.0 if is_bank else 10.0), f"Net Margin {nm:.1f}%"),
        _chk("Superior Capital Returns (ROE ≥14%)", roe >= 14.0, f"ROE {roe:.1f}%"),
    ]

    # 4. FINANCIAL HEALTH (6 checks — Bank-adapted vs Corporate)
    eq_grew = len(hist) >= 2 and _safe_float(hist[-1].get("equity_bn")) >= _safe_float(hist[-2].get("equity_bn"))
    if is_bank and bk:
        health_checks = [
            _chk("Core Capital > CBK Buffer (≥13.5%)", _safe_float(bk.get("core_capital_rwa_pct")) >= 13.5, f"CAR {bk.get('core_capital_rwa_pct')}% vs 10.5% min"),
            _chk("NPL Below Industry Avg (≤15.4%)", _safe_float(bk.get("npl_ratio_pct")) <= 15.4, f"NPL {bk.get('npl_ratio_pct')}% vs 15.4% avg"),
            _chk("Lean Cost-to-Income (≤49%)", _safe_float(bk.get("cost_to_income_pct")) <= 49.0, f"CIR {bk.get('cost_to_income_pct')}%"),
            _chk("Balanced Loan-to-Deposit (≤90%)", _safe_float(bk.get("ldr_pct")) <= 90.0, f"LDR {bk.get('ldr_pct')}%"),
            _chk("Diversified Non-Funded Income (≥28%)", _safe_float(bk.get("nfi_share_pct")) >= 28.0, f"NFI {bk.get('nfi_share_pct')}%"),
            _chk("Growing Shareholders' Equity", eq_grew, f"Equity KES {bs.get('equity_bn', 0)}B"),
        ]
    elif is_insurer:
        eq_a = _safe_float(r.get("equity_to_assets_pct"))
        de = _safe_float(r.get("debt_to_equity"))
        health_checks = [
            _chk("Strong Equity Cushion (≥15% Assets)", eq_a >= 15.0, f"Equity/Assets {eq_a:.1f}%"),
            _chk("Low Debt Leverage (D/E ≤0.25x)", de <= 0.25, f"D/E {de:.2f}x"),
            _chk("Positive Operating Cash Flow", _safe_float(bs.get("ocf_bn")) > 0, f"OCF KES {bs.get('ocf_bn', 0)}B"),
            _chk("Healthy Cash Liquidity", _safe_float(bs.get("cash_bn")) > _safe_float(bs.get("total_debt_bn")), f"Cash KES {bs.get('cash_bn', 0)}B"),
            _chk("Growing Shareholders' Equity", eq_grew, f"Equity KES {bs.get('equity_bn', 0)}B"),
            _chk("Positive ROA (≥1.5%)", _safe_float(r.get("roa_pct")) >= 1.5, f"ROA {r.get('roa_pct', 0)}%"),
        ]
    else:
        de = _safe_float(r.get("debt_to_equity"))
        cr = _safe_float(r.get("current_ratio"))
        ic = _safe_float(r.get("interest_coverage"))
        fcf = _safe_float(bs.get("fcf_bn"))
        health_checks = [
            _chk("Manageable Debt (D/E ≤0.85x)", de <= 0.85, f"D/E {de:.2f}x"),
            _chk("Short-Term Liquidity (CR ≥1.0x)", cr >= 1.0, f"Current Ratio {cr:.2f}x"),
            _chk("Interest Well Covered (≥4.0x)", ic >= 4.0, f"Interest Coverage {ic:.1f}x"),
            _chk("Positive Free Cash Flow", fcf > 0.0, f"FCF KES {fcf:.1f}B"),
            _chk("Strong Cash Reserves", _safe_float(bs.get("cash_bn")) >= _safe_float(bs.get("total_debt_bn")) * 0.25, f"Cash KES {bs.get('cash_bn', 0)}B"),
            _chk("Growing Shareholders' Equity", eq_grew, f"Equity KES {bs.get('equity_bn', 0)}B"),
        ]

    # 5. DIVIDENDS (6 checks — Kenya 5% WHT & T-Bill Calibrated)
    dps = _safe_float(r.get("dps_kes"))
    net_y = _safe_float(r.get("dividend_yield_net_resident_pct"))
    payout = _safe_float(r.get("payout_ratio_pct"))
    dps_stable = len(hist) >= 2 and _safe_float(hist[-1].get("dps")) >= _safe_float(hist[-2].get("dps")) * 0.95 and dps > 0
    dps_growing = len(hist) >= 3 and _safe_float(hist[-1].get("dps")) > _safe_float(hist[-3].get("dps"))
    div_checks = [
        _chk("Pays Cash Dividend", dps > 0.0, f"DPS KES {dps:.2f}/sh"),
        _chk("Notable Yield (Net ≥4.5%)", net_y >= 4.5, f"Net Yield {net_y:.1f}% (5% WHT)"),
        _chk("Beats 364d T-Bill (Net ≥7.65%)", net_y >= KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"], f"{net_y:.1f}% vs 7.65% Net T-Bill"),
        _chk("Sustainable Payout (15%–88%)", 15.0 <= payout <= 88.0, f"Payout Ratio {payout:.1f}%"),
        _chk("Stable Dividend (No Recent Cut)", dps_stable, "DPS held or raised YoY"),
        _chk("Growing Dividend Track Record", dps_growing, "DPS higher than 2Y ago"),
    ]

    axes = {
        "value": sum(1 for c in val_checks if c["passed"]),
        "future": sum(1 for c in fut_checks if c["passed"]),
        "past": sum(1 for c in past_checks if c["passed"]),
        "health": sum(1 for c in health_checks if c["passed"]),
        "dividend": sum(1 for c in div_checks if c["passed"]),
    }
    total = sum(axes.values())
    tone = "pos" if total >= 20 else ("warn" if total >= 13 else "neg")
    return {
        "axes": axes,
        "total": total,
        "max": 30,
        "tone": tone,
        "checks": {
            "value": val_checks,
            "future": fut_checks,
            "past": past_checks,
            "health": health_checks,
            "dividend": div_checks,
        },
    }


def _solve_xirr(cashflows: list[tuple[datetime, float]]) -> float | None:
    """Compute annualized Money-Weighted Rate of Return (XIRR %) via Newton-Raphson."""
    if len(cashflows) < 2:
        return None
    has_neg = any(cf < 0 for _, cf in cashflows)
    has_pos = any(cf > 0 for _, cf in cashflows)
    if not (has_neg and has_pos):
        return None
    t0 = min(dt for dt, _ in cashflows)
    pairs = [((dt - t0).days / 365.25, cf) for dt, cf in cashflows]
    max_t = max(t for t, _ in pairs)
    if max_t < 0.02:  # < 1 week: avoid exploding annualized numbers
        total_in = sum(-cf for _, cf in pairs if cf < 0)
        total_out = sum(cf for _, cf in pairs if cf > 0)
        return round(((total_out - total_in) / max(1e-6, total_in)) * 100.0, 2)

    rate = 0.15
    for _ in range(40):
        f = 0.0
        df = 0.0
        for t, cf in pairs:
            denom = (1.0 + rate) ** t
            if denom <= 1e-12:
                return None
            f += cf / denom
            if t > 0:
                df -= (t * cf) / ((1.0 + rate) ** (t + 1.0))
        if abs(f) < 1e-6:
            break
        if abs(df) < 1e-12:
            break
        nxt = rate - f / df
        if nxt <= -0.95:
            nxt = -0.90
        elif nxt > 5.0:
            nxt = 5.0
        if abs(nxt - rate) < 1e-6:
            rate = nxt
            break
        rate = nxt
    return round(max(-95.0, min(500.0, rate * 100.0)), 2)


class KenyaPortfolioTrackerEngine:
    """SQLite-persisted Kenyan Stocks Portfolio Tracker, Benchmark Comparator & Discovery Engine."""

    def __init__(
        self,
        *,
        db_path: Path | str,
        market_hub: MarketDataHub,
        kenya_stocks: KenyaStocksResearchEngine,
    ) -> None:
        self.db_path = Path(db_path)
        self.market_hub = market_hub
        self.kenya_stocks = kenya_stocks
        self._lock = threading.RLock()
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_sqlite(self.db_path) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ke_stock_holdings (
                    holding_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL UNIQUE,
                    shares REAL NOT NULL,
                    avg_buy_price_kes REAL NOT NULL,
                    purchase_date TEXT NOT NULL,
                    brokerage_fee_kes REAL NOT NULL DEFAULT 0.0,
                    target_weight_pct REAL DEFAULT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ke_stock_transactions (
                    tx_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    tx_type TEXT NOT NULL,
                    shares REAL NOT NULL DEFAULT 0.0,
                    price_kes REAL NOT NULL DEFAULT 0.0,
                    fee_kes REAL NOT NULL DEFAULT 0.0,
                    amount_kes REAL NOT NULL DEFAULT 0.0,
                    realized_pnl_kes REAL NOT NULL DEFAULT 0.0,
                    tx_date TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ke_portfolio_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Settings CRUD
    # ------------------------------------------------------------------
    def get_settings(self) -> dict[str, Any]:
        defaults = {
            "monthly_dividend_goal_kes": 25_000.0,
            "resident_wht": True,
            "default_benchmark": "NASI",
        }
        with self._lock, connect_sqlite(self.db_path) as conn:
            rows = conn.execute("SELECT key, value FROM ke_portfolio_settings").fetchall()
        for k, v in rows:
            if k == "monthly_dividend_goal_kes":
                defaults[k] = max(0.0, _safe_float(v, 25_000.0))
            elif k == "resident_wht":
                defaults[k] = str(v).lower() in ("1", "true", "yes")
            elif k == "default_benchmark" and str(v).upper() in _BENCHMARKS:
                defaults[k] = str(v).upper()
        return defaults

    def update_settings(
        self,
        *,
        monthly_dividend_goal_kes: float | None = None,
        resident_wht: bool | None = None,
        default_benchmark: str | None = None,
    ) -> dict[str, Any]:
        updates: dict[str, str] = {}
        if monthly_dividend_goal_kes is not None:
            updates["monthly_dividend_goal_kes"] = str(max(0.0, float(monthly_dividend_goal_kes)))
        if resident_wht is not None:
            updates["resident_wht"] = "true" if resident_wht else "false"
        if default_benchmark is not None and default_benchmark.upper() in _BENCHMARKS:
            updates["default_benchmark"] = default_benchmark.upper()
        if updates:
            with self._lock, connect_sqlite(self.db_path) as conn:
                for k, v in updates.items():
                    conn.execute(
                        "INSERT INTO ke_portfolio_settings(key, value) VALUES(?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (k, v),
                    )
                conn.commit()
        return self.get_settings()

    # ------------------------------------------------------------------
    # Holdings & Transactions CRUD
    # ------------------------------------------------------------------
    def list_raw_holdings(self) -> list[dict[str, Any]]:
        with self._lock, connect_sqlite(self.db_path) as conn:
            rows = conn.execute(
                "SELECT holding_id, symbol, shares, avg_buy_price_kes, purchase_date, "
                "brokerage_fee_kes, target_weight_pct, notes, created_at, updated_at "
                "FROM ke_stock_holdings ORDER BY symbol ASC"
            ).fetchall()
        return [
            {
                "holding_id": r[0],
                "symbol": r[1],
                "shares": float(r[2]),
                "avg_buy_price_kes": float(r[3]),
                "purchase_date": r[4],
                "brokerage_fee_kes": float(r[5]),
                "target_weight_pct": float(r[6]) if r[6] is not None else None,
                "notes": r[7] or "",
                "created_at": r[8],
                "updated_at": r[9],
            }
            for r in rows
        ]

    def list_transactions(self, *, symbol: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, connect_sqlite(self.db_path) as conn:
            if symbol:
                rows = conn.execute(
                    "SELECT tx_id, symbol, tx_type, shares, price_kes, fee_kes, amount_kes, "
                    "realized_pnl_kes, tx_date, notes, created_at "
                    "FROM ke_stock_transactions WHERE symbol = ? ORDER BY tx_date DESC, created_at DESC LIMIT ?",
                    (symbol.upper().strip(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT tx_id, symbol, tx_type, shares, price_kes, fee_kes, amount_kes, "
                    "realized_pnl_kes, tx_date, notes, created_at "
                    "FROM ke_stock_transactions ORDER BY tx_date DESC, created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [
            {
                "tx_id": r[0],
                "symbol": r[1],
                "tx_type": r[2],
                "shares": float(r[3]),
                "price_kes": float(r[4]),
                "fee_kes": float(r[5]),
                "amount_kes": float(r[6]),
                "realized_pnl_kes": float(r[7]),
                "tx_date": r[8],
                "notes": r[9] or "",
                "created_at": r[10],
            }
            for r in rows
        ]

    def add_or_buy_holding(
        self,
        *,
        symbol: str,
        shares: float,
        avg_buy_price_kes: float,
        purchase_date: str | None = None,
        include_nse_fees: bool = True,
        target_weight_pct: float | None = None,
        notes: str = "",
        mode: str = "buy",  # "buy" averages into existing lot; "replace" overwrites shares/avg
    ) -> dict[str, Any]:
        sym = symbol.upper().strip()
        if sym not in self.kenya_stocks.all_profiles():
            raise KeyError(f"Unsupported NSE symbol: {sym}")
        qty = float(shares)
        px = float(avg_buy_price_kes)
        if qty <= 0 or px <= 0:
            raise ValueError("Shares and average buy price must both be positive")

        dt_str = (purchase_date or datetime.now(UTC).strftime("%Y-%m-%d"))[:10]
        gross = round(qty * px, 2)
        fee_kes = 0.0
        if include_nse_fees:
            fee_info = self.kenya_stocks.compute_nse_trade_fees(amount_kes=gross, share_price_kes=px)
            fee_kes = float(fee_info["breakdown_one_side"]["total_one_side_kes"])

        now = utc_now_iso()
        with self._lock, connect_sqlite(self.db_path) as conn:
            existing = conn.execute(
                "SELECT holding_id, shares, avg_buy_price_kes, purchase_date, brokerage_fee_kes, target_weight_pct, notes "
                "FROM ke_stock_holdings WHERE symbol = ?",
                (sym,),
            ).fetchone()

            if existing and mode != "replace":
                hid, old_qty, old_px, old_dt, old_fee, old_tw, old_notes = existing
                new_qty = float(old_qty) + qty
                new_avg = round(((float(old_qty) * float(old_px)) + (qty * px)) / new_qty, 4)
                new_fee = round(float(old_fee) + fee_kes, 2)
                keep_dt = min(str(old_dt), dt_str)
                tw = target_weight_pct if target_weight_pct is not None else old_tw
                conn.execute(
                    "UPDATE ke_stock_holdings SET shares=?, avg_buy_price_kes=?, purchase_date=?, "
                    "brokerage_fee_kes=?, target_weight_pct=?, notes=?, updated_at=? WHERE holding_id=?",
                    (new_qty, new_avg, keep_dt, new_fee, tw, notes or old_notes, now, hid),
                )
            elif existing and mode == "replace":
                hid = existing[0]
                conn.execute(
                    "UPDATE ke_stock_holdings SET shares=?, avg_buy_price_kes=?, purchase_date=?, "
                    "brokerage_fee_kes=?, target_weight_pct=?, notes=?, updated_at=? WHERE holding_id=?",
                    (qty, px, dt_str, fee_kes, target_weight_pct, notes, now, hid),
                )
            else:
                hid = f"ke_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    "INSERT INTO ke_stock_holdings(holding_id, symbol, shares, avg_buy_price_kes, purchase_date, "
                    "brokerage_fee_kes, target_weight_pct, notes, created_at, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (hid, sym, qty, px, dt_str, fee_kes, target_weight_pct, notes, now, now),
                )

            tx_id = f"tx_{uuid.uuid4().hex[:10]}"
            conn.execute(
                "INSERT INTO ke_stock_transactions(tx_id, symbol, tx_type, shares, price_kes, fee_kes, "
                "amount_kes, realized_pnl_kes, tx_date, notes, created_at) "
                "VALUES(?, ?, 'BUY', ?, ?, ?, ?, 0.0, ?, ?, ?)",
                (tx_id, sym, qty, px, fee_kes, round(gross + fee_kes, 2), dt_str, notes or f"Bought {qty:g} {sym}", now),
            )
            conn.commit()
        return {"holding_id": hid, "symbol": sym, "tx_id": tx_id}

    def edit_holding(
        self,
        holding_id: str,
        *,
        shares: float | None = None,
        avg_buy_price_kes: float | None = None,
        purchase_date: str | None = None,
        target_weight_pct: float | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, connect_sqlite(self.db_path) as conn:
            row = conn.execute(
                "SELECT holding_id, symbol, shares, avg_buy_price_kes, purchase_date, target_weight_pct, notes "
                "FROM ke_stock_holdings WHERE holding_id = ?",
                (holding_id,),
            ).fetchone()
            if not row:
                raise KeyError(f"Holding not found: {holding_id}")
            new_shares = float(shares) if shares is not None else float(row[2])
            new_avg = float(avg_buy_price_kes) if avg_buy_price_kes is not None else float(row[3])
            if new_shares <= 0 or new_avg <= 0:
                raise ValueError("Shares and average buy price must be positive")
            new_dt = (purchase_date or row[4])[:10]
            new_tw = target_weight_pct if target_weight_pct is not None else row[5]
            new_notes = notes if notes is not None else row[6]
            conn.execute(
                "UPDATE ke_stock_holdings SET shares=?, avg_buy_price_kes=?, purchase_date=?, "
                "target_weight_pct=?, notes=?, updated_at=? WHERE holding_id=?",
                (new_shares, new_avg, new_dt, new_tw, new_notes, utc_now_iso(), holding_id),
            )
            conn.commit()
        return {"holding_id": holding_id, "symbol": row[1], "shares": new_shares, "avg_buy_price_kes": new_avg}

    def sell_holding(
        self,
        *,
        symbol: str,
        shares: float,
        sell_price_kes: float,
        tx_date: str | None = None,
        include_nse_fees: bool = True,
        notes: str = "",
    ) -> dict[str, Any]:
        sym = symbol.upper().strip()
        qty = float(shares)
        px = float(sell_price_kes)
        if qty <= 0 or px <= 0:
            raise ValueError("Sell shares and price must be positive")
        dt_str = (tx_date or datetime.now(UTC).strftime("%Y-%m-%d"))[:10]
        gross = round(qty * px, 2)
        fee_kes = 0.0
        if include_nse_fees:
            fee_info = self.kenya_stocks.compute_nse_trade_fees(amount_kes=gross, share_price_kes=px)
            fee_kes = float(fee_info["breakdown_one_side"]["total_one_side_kes"])

        now = utc_now_iso()
        with self._lock, connect_sqlite(self.db_path) as conn:
            row = conn.execute(
                "SELECT holding_id, shares, avg_buy_price_kes FROM ke_stock_holdings WHERE symbol = ?",
                (sym,),
            ).fetchone()
            if not row:
                raise KeyError(f"No holding found for {sym}")
            hid, held_qty, avg_px = row
            if qty > float(held_qty) + 1e-6:
                raise ValueError(f"Cannot sell {qty:g} {sym}; only {float(held_qty):g} held")
            rem = max(0.0, float(held_qty) - qty)
            realized_pnl = round((px - float(avg_px)) * qty - fee_kes, 2)  # 0% NSE CGT!
            if rem <= 1e-6:
                conn.execute("DELETE FROM ke_stock_holdings WHERE holding_id = ?", (hid,))
            else:
                conn.execute(
                    "UPDATE ke_stock_holdings SET shares=?, updated_at=? WHERE holding_id=?",
                    (rem, now, hid),
                )
            tx_id = f"tx_{uuid.uuid4().hex[:10]}"
            conn.execute(
                "INSERT INTO ke_stock_transactions(tx_id, symbol, tx_type, shares, price_kes, fee_kes, "
                "amount_kes, realized_pnl_kes, tx_date, notes, created_at) "
                "VALUES(?, ?, 'SELL', ?, ?, ?, ?, ?, ?, ?, ?)",
                (tx_id, sym, qty, px, fee_kes, round(gross - fee_kes, 2), realized_pnl, dt_str, notes or f"Sold {qty:g} {sym}", now),
            )
            conn.commit()
        return {"tx_id": tx_id, "symbol": sym, "realized_pnl_kes": realized_pnl, "remaining_shares": rem}

    def record_dividend(
        self,
        *,
        symbol: str,
        gross_amount_kes: float,
        tx_date: str | None = None,
        resident_wht: bool | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        sym = symbol.upper().strip()
        gross = float(gross_amount_kes)
        if gross <= 0:
            raise ValueError("Dividend amount must be positive")
        settings = self.get_settings()
        is_res = settings["resident_wht"] if resident_wht is None else resident_wht
        wht_rate = (KENYA_MACRO_BENCHMARKS["resident_div_wht_pct"] if is_res else KENYA_MACRO_BENCHMARKS["non_resident_div_wht_pct"]) / 100.0
        wht_kes = round(gross * wht_rate, 2)
        net_kes = round(gross - wht_kes, 2)
        dt_str = (tx_date or datetime.now(UTC).strftime("%Y-%m-%d"))[:10]
        tx_id = f"tx_{uuid.uuid4().hex[:10]}"
        with self._lock, connect_sqlite(self.db_path) as conn:
            conn.execute(
                "INSERT INTO ke_stock_transactions(tx_id, symbol, tx_type, shares, price_kes, fee_kes, "
                "amount_kes, realized_pnl_kes, tx_date, notes, created_at) "
                "VALUES(?, ?, 'DIVIDEND', 0.0, 0.0, ?, ?, ?, ?, ?, ?)",
                (tx_id, sym, wht_kes, net_kes, net_kes, dt_str, notes or f"Dividend ({sym})", utc_now_iso()),
            )
            conn.commit()
        return {"tx_id": tx_id, "symbol": sym, "gross_kes": gross, "wht_kes": wht_kes, "net_kes": net_kes}

    def delete_holding(self, holding_id: str) -> bool:
        with self._lock, connect_sqlite(self.db_path) as conn:
            cur = conn.execute("DELETE FROM ke_stock_holdings WHERE holding_id = ?", (holding_id,))
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Historical Return Series & Benchmark Comparison Math
    # ------------------------------------------------------------------
    def _get_symbol_daily_closes(self, symbol: str, n_points: int) -> list[float]:
        """Get daily closing prices from MarketDataHub with deterministic smooth fallback."""
        bars = self.market_hub.get_historical_bars(symbol, count=max(n_points + 2, 30), timeframe="D1")
        closes = [float(b["close"]) for b in bars if _safe_float(b.get("close")) > 0]
        if len(closes) >= n_points:
            return closes[-n_points:]
        if closes:
            pad = [closes[0]] * (n_points - len(closes))
            return pad + closes
        q = self.market_hub.get_quote(symbol)
        px = float(q.price) if q is not None and float(q.price) > 0 else 100.0
        return [px] * n_points

    def _build_benchmark_curve(
        self,
        *,
        enriched: list[dict[str, Any]],
        benchmark: str,
        range_key: str,
    ) -> dict[str, Any]:
        """Build aligned Portfolio Value Curve, TWR % vs Benchmark %, and Risk Ratios."""
        bm_key = benchmark.upper().strip()
        if bm_key not in _BENCHMARKS:
            bm_key = "NASI"
        bm_meta = _BENCHMARKS[bm_key]
        rk = range_key.upper().strip()
        n_days = _RANGE_DAYS.get(rk, 126)

        today = datetime.now(UTC).date()
        dates = [(today - timedelta(days=int(round((n_days - 1 - i) * 365.0 / 252.0)))).isoformat() for i in range(n_days)]

        # Benchmark daily returns series
        if bm_meta["type"] == "fixed":
            daily_r = (1.0 + bm_meta["annual_drift_pct"] / 100.0) ** (1.0 / 252.0) - 1.0
            bm_vals = [100.0 * ((1.0 + daily_r) ** i) for i in range(n_days)]
        else:
            bm_vals = self._get_symbol_daily_closes(bm_meta["symbol"], n_days)

        bm_base = bm_vals[0] if bm_vals and bm_vals[0] > 0 else 100.0
        bm_ret_series = [round(((v / bm_base) - 1.0) * 100.0, 2) for v in bm_vals]

        if not enriched:
            return {
                "range": rk,
                "benchmark": bm_key,
                "benchmark_label": bm_meta["label"],
                "available_benchmarks": [
                    {"id": k, "label": v["label"]} for k, v in _BENCHMARKS.items()
                ],
                "series": [
                    {
                        "date": dates[i],
                        "portfolio_value_kes": 0.0,
                        "cost_basis_kes": 0.0,
                        "portfolio_return_pct": 0.0,
                        "benchmark_return_pct": bm_ret_series[i],
                    }
                    for i in range(n_days)
                ],
                "twr_pct": 0.0,
                "benchmark_return_pct": bm_ret_series[-1] if bm_ret_series else 0.0,
                "alpha_pct": 0.0,
                "risk": {
                    "beta": 0.0,
                    "annual_volatility_pct": 0.0,
                    "sharpe_ratio": 0.0,
                    "sortino_ratio": 0.0,
                    "max_drawdown_pct": 0.0,
                    "upside_capture_pct": 0.0,
                    "downside_capture_pct": 0.0,
                },
            }

        # Reconstruct portfolio value series normalized so last point == exact live market value
        total_cost = sum(h["cost_basis_kes"] for h in enriched)
        port_vals = [0.0] * n_days
        for h in enriched:
            closes = self._get_symbol_daily_closes(h["symbol"], n_days)
            last_c = closes[-1] if closes[-1] > 0 else 1.0
            scale = h["current_price_kes"] / last_c
            qty = h["shares"]
            for i in range(n_days):
                port_vals[i] += closes[i] * scale * qty

        p0 = port_vals[0] if port_vals[0] > 0 else max(1.0, total_cost)
        port_ret_series = [round(((v / p0) - 1.0) * 100.0, 2) for v in port_vals]

        # Daily simple returns for institutional risk metrics
        p_rets = [(port_vals[i] / port_vals[i - 1]) - 1.0 for i in range(1, n_days) if port_vals[i - 1] > 0]
        b_rets = [(bm_vals[i] / bm_vals[i - 1]) - 1.0 for i in range(1, n_days) if bm_vals[i - 1] > 0]
        m = min(len(p_rets), len(b_rets))

        # Annualized volatility, Sharpe, Sortino, Max Drawdown, Beta, Up/Down Capture
        rf_daily = (KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"] / 100.0) / 252.0
        mean_p = sum(p_rets) / max(1, len(p_rets))
        var_p = sum((r - mean_p) ** 2 for r in p_rets) / max(1, len(p_rets) - 1)
        std_p = math.sqrt(max(0.0, var_p))
        ann_vol = round(std_p * math.sqrt(252.0) * 100.0, 2)
        ann_ret = ((port_vals[-1] / p0) ** (252.0 / max(1, n_days - 1)) - 1.0) if p0 > 0 and port_vals[-1] > 0 else 0.0
        sharpe = round((ann_ret - KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"] / 100.0) / max(1e-4, std_p * math.sqrt(252.0)), 2) if std_p > 1e-6 else 0.0

        downside = [min(0.0, r - rf_daily) for r in p_rets]
        down_dev = math.sqrt(sum(d * d for d in downside) / max(1, len(downside))) * math.sqrt(252.0)
        sortino = round((ann_ret - KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"] / 100.0) / max(1e-4, down_dev), 2) if down_dev > 1e-6 else 0.0

        peak = port_vals[0]
        max_dd = 0.0
        for v in port_vals:
            if v > peak:
                peak = v
            if peak > 0:
                dd = (peak - v) / peak
                if dd > max_dd:
                    max_dd = dd

        beta = 1.0
        up_cap = 100.0
        dn_cap = 100.0
        if m >= 5 and bm_meta["type"] != "fixed":
            pr = p_rets[-m:]
            br = b_rets[-m:]
            mp = sum(pr) / m
            mb = sum(br) / m
            cov = sum((pr[i] - mp) * (br[i] - mb) for i in range(m)) / max(1, m - 1)
            var_b = sum((br[i] - mb) ** 2 for i in range(m)) / max(1, m - 1)
            beta = round(cov / var_b, 2) if var_b > 1e-10 else 1.0
            up_idx = [i for i in range(m) if br[i] > 0]
            dn_idx = [i for i in range(m) if br[i] < 0]
            if up_idx:
                b_up = sum(br[i] for i in up_idx)
                p_up = sum(pr[i] for i in up_idx)
                up_cap = round((p_up / b_up) * 100.0, 1) if abs(b_up) > 1e-8 else 100.0
            if dn_idx:
                b_dn = sum(br[i] for i in dn_idx)
                p_dn = sum(pr[i] for i in dn_idx)
                dn_cap = round((p_dn / b_dn) * 100.0, 1) if abs(b_dn) > 1e-8 else 100.0
        elif bm_meta["type"] == "fixed":
            beta = 0.0

        twr_pct = port_ret_series[-1]
        bm_end_pct = bm_ret_series[-1]
        alpha_pct = round(twr_pct - bm_end_pct, 2)

        series = [
            {
                "date": dates[i],
                "portfolio_value_kes": round(port_vals[i], 2),
                "cost_basis_kes": round(total_cost, 2),
                "portfolio_return_pct": port_ret_series[i],
                "benchmark_return_pct": bm_ret_series[i],
            }
            for i in range(n_days)
        ]

        return {
            "range": rk,
            "benchmark": bm_key,
            "benchmark_label": bm_meta["label"],
            "available_benchmarks": [{"id": k, "label": v["label"]} for k, v in _BENCHMARKS.items()],
            "series": series,
            "twr_pct": twr_pct,
            "benchmark_return_pct": bm_end_pct,
            "alpha_pct": alpha_pct,
            "outperforming": alpha_pct >= 0.0,
            "risk": {
                "beta": beta,
                "annual_volatility_pct": ann_vol,
                "sharpe_ratio": sharpe,
                "sortino_ratio": sortino,
                "max_drawdown_pct": round(max_dd * 100.0, 2),
                "upside_capture_pct": up_cap,
                "downside_capture_pct": dn_cap,
            },
        }

    # ------------------------------------------------------------------
    # Full Portfolio Snapshot (Simply Wall St + IBKR + Snowball + Discovery)
    # ------------------------------------------------------------------
    def get_portfolio_dashboard(
        self,
        *,
        benchmark: str | None = None,
        range_key: str = "6M",
        include_news: bool = True,
        refresh_news: bool = False,
    ) -> dict[str, Any]:
        """Compute complete Kenyan Stock Portfolio Dashboard, Dividends, Snowflake, Benchmarks & Discovery."""
        settings = self.get_settings()
        bm = (benchmark or settings["default_benchmark"] or "NASI").upper()
        is_res = bool(settings["resident_wht"])
        wht_rate = (KENYA_MACRO_BENCHMARKS["resident_div_wht_pct"] if is_res else KENYA_MACRO_BENCHMARKS["non_resident_div_wht_pct"]) / 100.0
        wht_mult = 1.0 - wht_rate
        usdkes = self.market_hub.usdkes_rate() if hasattr(self.market_hub, "usdkes_rate") else 130.12
        if not usdkes or usdkes <= 0:
            usdkes = 130.12

        raw_holdings = self.list_raw_holdings()
        txs = self.list_transactions(limit=200)

        realized_pnl_kes = round(sum(t["realized_pnl_kes"] for t in txs if t["tx_type"] == "SELL"), 2)
        received_divs_kes = round(sum(t["amount_kes"] for t in txs if t["tx_type"] == "DIVIDEND"), 2)

        enriched: list[dict[str, Any]] = []
        company_cache: dict[str, dict[str, Any]] = {}
        snowflake_cache: dict[str, dict[str, Any]] = {}

        total_value_kes = 0.0
        total_cost_kes = 0.0
        total_fees_kes = 0.0
        total_day_pnl_kes = 0.0
        total_fair_value_kes = 0.0
        annual_div_gross_kes = 0.0
        annual_div_net_kes = 0.0

        for h in raw_holdings:
            sym = h["symbol"]
            c = self.kenya_stocks.get_company_analysis(sym, include_news=False)
            company_cache[sym] = c
            sf = compute_stock_snowflake(c)
            snowflake_cache[sym] = sf

            px = float(c["price_kes"])
            prev_px = float(c["quote"].get("prev_close") or px)
            chg_pct = float(c["quote"].get("change_pct") or 0.0)
            shares = float(h["shares"])
            avg_px = float(h["avg_buy_price_kes"])
            fee_kes = float(h["brokerage_fee_kes"])

            val_kes = round(shares * px, 2)
            cost_kes = round(shares * avg_px, 2)
            unreal_kes = round(val_kes - cost_kes, 2)
            unreal_pct = round((unreal_kes / cost_kes) * 100.0, 2) if cost_kes > 0 else 0.0
            day_kes = round(shares * (px - prev_px), 2)

            fv_ps = float(c["fair_value"]["composite_kes"])
            fv_total = round(shares * fv_ps, 2)
            dps = float(c["ratios"]["dps_kes"])
            div_gross = round(shares * dps, 2)
            div_net = round(div_gross * wht_mult, 2)
            yoc_gross = round((dps / avg_px) * 100.0, 2) if avg_px > 0 else 0.0
            yoc_net = round(yoc_gross * wht_mult, 2)
            curr_yield_net = round(((dps / px) * 100.0) * wht_mult, 2) if px > 0 else 0.0

            h5 = next((x for x in c["multi_horizon"] if x["years"] == 5.0), None)
            div_score = sf["axes"]["dividend"]
            div_safety = "SAFE (A)" if div_score >= 5 else ("SOLID (B)" if div_score >= 3 else "WATCH (C)")

            total_value_kes += val_kes
            total_cost_kes += cost_kes
            total_fees_kes += fee_kes
            total_day_pnl_kes += day_kes
            total_fair_value_kes += fv_total
            annual_div_gross_kes += div_gross
            annual_div_net_kes += div_net

            enriched.append(
                {
                    "holding_id": h["holding_id"],
                    "symbol": sym,
                    "name": c["name"],
                    "sector": c["sector"],
                    "model_type": c["model_type"],
                    "shares": shares,
                    "avg_buy_price_kes": avg_px,
                    "current_price_kes": px,
                    "day_change_pct": chg_pct,
                    "day_pnl_kes": day_kes,
                    "cost_basis_kes": cost_kes,
                    "brokerage_fee_kes": fee_kes,
                    "market_value_kes": val_kes,
                    "market_value_usd": round(val_kes / usdkes, 2),
                    "unrealized_pnl_kes": unreal_kes,
                    "unrealized_pnl_pct": unreal_pct,
                    "weight_pct": 0.0,  # filled below
                    "target_weight_pct": h["target_weight_pct"],
                    "fair_value_per_share_kes": fv_ps,
                    "fair_value_total_kes": fv_total,
                    "margin_of_safety_pct": c["fair_value"]["margin_of_safety_pct"],
                    "verdict": c["fair_value"]["verdict"],
                    "verdict_tone": c["fair_value"]["verdict_tone"],
                    "ttm_pe": c["ratios"]["ttm_pe"],
                    "pb_ratio": c["ratios"]["pb_ratio"],
                    "roe_pct": c["ratios"]["roe_pct"],
                    "dps_kes": dps,
                    "annual_div_gross_kes": div_gross,
                    "annual_div_net_kes": div_net,
                    "div_yield_net_pct": curr_yield_net,
                    "yield_on_cost_net_pct": yoc_net,
                    "payout_ratio_pct": c["ratios"]["payout_ratio_pct"],
                    "div_safety": div_safety,
                    "score_1000x": c["scorecard"]["total"],
                    "grade_1000x": c["scorecard"]["grade"],
                    "snowflake": sf,
                    "target_5y_base_kes": h5["base"]["price_kes"] if h5 else None,
                    "cagr_5y_total_pct": h5["base"]["total_cagr_pct"] if h5 else None,
                    "purchase_date": h["purchase_date"],
                    "notes": h["notes"],
                }
            )

        # Assign weights & sort by market value
        for item in enriched:
            item["weight_pct"] = round((item["market_value_kes"] / total_value_kes) * 100.0, 2) if total_value_kes > 0 else 0.0
        enriched.sort(key=lambda x: x["market_value_kes"], reverse=True)

        # Weighted Portfolio Snowflake (0-6 per axis)
        port_sf_axes = {"value": 0.0, "future": 0.0, "past": 0.0, "health": 0.0, "dividend": 0.0}
        if total_value_kes > 0:
            for item in enriched:
                w = item["market_value_kes"] / total_value_kes
                for ax in port_sf_axes:
                    port_sf_axes[ax] += item["snowflake"]["axes"][ax] * w
        port_sf_axes = {k: round(v, 1) for k, v in port_sf_axes.items()}
        port_sf_total = round(sum(port_sf_axes.values()), 1)
        port_sf = {
            "axes": port_sf_axes,
            "total": port_sf_total,
            "max": 30,
            "tone": "pos" if port_sf_total >= 20 else ("warn" if port_sf_total >= 13 else "neg"),
        }

        # Portfolio-level Valuation (Simply Wall St "One Fair Value for Your Whole Portfolio")
        port_fv_upside = round(((total_fair_value_kes - total_value_kes) / total_value_kes) * 100.0, 1) if total_value_kes > 0 else 0.0
        port_mos = round(((total_fair_value_kes - total_value_kes) / total_fair_value_kes) * 100.0, 1) if total_fair_value_kes > 0 else 0.0
        port_verdict = (
            "UNDERVALUED" if port_mos >= 10.0 else
            "OVERVALUED" if port_mos <= -10.0 else "FAIR VALUE"
        )
        w_pe = round(sum((x["ttm_pe"] or 0.0) * (x["weight_pct"] / 100.0) for x in enriched if x["ttm_pe"]), 2) if enriched else 0.0
        w_pb = round(sum((x["pb_ratio"] or 0.0) * (x["weight_pct"] / 100.0) for x in enriched if x["pb_ratio"]), 2) if enriched else 0.0
        w_roe = round(sum((x["roe_pct"] or 0.0) * (x["weight_pct"] / 100.0) for x in enriched if x["roe_pct"]), 1) if enriched else 0.0

        # Total Return & Money-Weighted Return (XIRR)
        unrealized_total_kes = round(total_value_kes - total_cost_kes, 2)
        unrealized_total_pct = round((unrealized_total_kes / total_cost_kes) * 100.0, 2) if total_cost_kes > 0 else 0.0
        total_return_kes = round(unrealized_total_kes + realized_pnl_kes + received_divs_kes, 2)
        total_return_pct = round((total_return_kes / total_cost_kes) * 100.0, 2) if total_cost_kes > 0 else 0.0
        day_pnl_pct = round((total_day_pnl_kes / max(1.0, total_value_kes - total_day_pnl_kes)) * 100.0, 2) if total_value_kes > 0 else 0.0

        # XIRR from transactions (or fallback to holding purchase dates)
        cashflows: list[tuple[datetime, float]] = []
        if txs:
            for t in txs:
                dt = _parse_iso_date(t["tx_date"])
                if t["tx_type"] == "BUY":
                    cashflows.append((dt, -abs(t["amount_kes"])))
                elif t["tx_type"] in ("SELL", "DIVIDEND"):
                    cashflows.append((dt, abs(t["amount_kes"])))
        else:
            for h in enriched:
                cashflows.append((_parse_iso_date(h["purchase_date"]), -h["cost_basis_kes"]))
        if total_value_kes > 0:
            cashflows.append((datetime.now(UTC), total_value_kes))
        xirr_pct = _solve_xirr(cashflows)

        # Benchmark Comparison & Performance Series
        perf = self._build_benchmark_curve(enriched=enriched, benchmark=bm, range_key=range_key)

        # Sector Allocation, Diversification Score (HHI) & Rebalancing Plan
        sector_map: dict[str, dict[str, Any]] = {}
        for item in enriched:
            sec = item["sector"]
            if sec not in sector_map:
                sector_map[sec] = {"sector": sec, "value_kes": 0.0, "weight_pct": 0.0, "count": 0, "symbols": []}
            sector_map[sec]["value_kes"] = round(sector_map[sec]["value_kes"] + item["market_value_kes"], 2)
            sector_map[sec]["count"] += 1
            sector_map[sec]["symbols"].append(item["symbol"])
        sectors_list = sorted(sector_map.values(), key=lambda s: s["value_kes"], reverse=True)
        for s in sectors_list:
            s["weight_pct"] = round((s["value_kes"] / total_value_kes) * 100.0, 1) if total_value_kes > 0 else 0.0

        # HHI Diversification Score (0-100)
        if enriched and total_value_kes > 0:
            hhi_stock = sum((x["weight_pct"] / 100.0) ** 2 for x in enriched)
            hhi_sec = sum((s["weight_pct"] / 100.0) ** 2 for s in sectors_list)
            # 1 stock -> HHI=1.0 -> score ~15; 8+ diversified stocks across 4+ sectors -> score ~90+
            div_score = int(round(max(10.0, min(100.0, (1.0 - 0.6 * hhi_stock - 0.4 * hhi_sec) * 115.0))))
        else:
            div_score = 0

        # Rebalancer (compare against user target_weight_pct or equal-weight baseline)
        n_h = len(enriched)
        rebalance_rows: list[dict[str, Any]] = []
        if n_h > 0 and total_value_kes > 0:
            eq_target = round(100.0 / n_h, 1)
            for item in enriched:
                t_w = item["target_weight_pct"] if item["target_weight_pct"] is not None else eq_target
                drift_pct = round(item["weight_pct"] - t_w, 1)
                delta_kes = round(((t_w - item["weight_pct"]) / 100.0) * total_value_kes, 0)
                action = "ON TARGET" if abs(drift_pct) < 2.5 else ("BUY" if delta_kes > 0 else "TRIM")
                rebalance_rows.append(
                    {
                        "symbol": item["symbol"],
                        "current_weight_pct": item["weight_pct"],
                        "target_weight_pct": t_w,
                        "drift_pct": drift_pct,
                        "action": action,
                        "amount_kes": abs(delta_kes),
                        "shares_est": int(abs(delta_kes) // max(0.05, item["current_price_kes"])),
                    }
                )

        # 12-Month Dividend Calendar & Deep Dividend Analysis (Simply Wall St + Snowball + DivTracker)
        monthly_cal: list[dict[str, Any]] = [
            {"month": i + 1, "label": _MONTH_LABELS[i], "gross_kes": 0.0, "net_kes": 0.0, "payers": []}
            for i in range(12)
        ]
        div_contributors: list[dict[str, Any]] = []
        for item in enriched:
            if item["annual_div_gross_kes"] <= 0:
                continue
            sched = _NSE_DIVIDEND_MONTHS.get(item["symbol"], [(6, 1.0, "Final")])
            for m_num, frac, lbl in sched:
                g_m = round(item["annual_div_gross_kes"] * frac, 2)
                n_m = round(item["annual_div_net_kes"] * frac, 2)
                slot = monthly_cal[m_num - 1]
                slot["gross_kes"] = round(slot["gross_kes"] + g_m, 2)
                slot["net_kes"] = round(slot["net_kes"] + n_m, 2)
                slot["payers"].append({"symbol": item["symbol"], "type": lbl, "net_kes": n_m})
            div_contributors.append(
                {
                    "symbol": item["symbol"],
                    "name": item["name"],
                    "annual_gross_kes": item["annual_div_gross_kes"],
                    "annual_net_kes": item["annual_div_net_kes"],
                    "share_of_income_pct": round((item["annual_div_net_kes"] / annual_div_net_kes) * 100.0, 1) if annual_div_net_kes > 0 else 0.0,
                    "div_yield_net_pct": item["div_yield_net_pct"],
                    "yield_on_cost_net_pct": item["yield_on_cost_net_pct"],
                    "payout_ratio_pct": item["payout_ratio_pct"],
                    "safety": item["div_safety"],
                }
            )
        div_contributors.sort(key=lambda x: x["annual_net_kes"], reverse=True)

        port_div_yield_net = round((annual_div_net_kes / total_value_kes) * 100.0, 2) if total_value_kes > 0 else 0.0
        port_div_yield_gross = round((annual_div_gross_kes / total_value_kes) * 100.0, 2) if total_value_kes > 0 else 0.0
        port_yoc_net = round((annual_div_net_kes / total_cost_kes) * 100.0, 2) if total_cost_kes > 0 else 0.0
        monthly_avg_net = round(annual_div_net_kes / 12.0, 2)
        goal_mo = float(settings["monthly_dividend_goal_kes"])
        goal_pct = round(min(100.0, (monthly_avg_net / goal_mo) * 100.0), 1) if goal_mo > 0 else 0.0

        # Automated Simply Wall St Risk & Reward Flags
        alerts: list[dict[str, str]] = []
        if enriched:
            top_h = enriched[0]
            if top_h["weight_pct"] >= 35.0 and len(enriched) > 1:
                alerts.append({"tone": "warn", "title": f"High Single-Stock Concentration ({top_h['symbol']} {top_h['weight_pct']}%)", "detail": "Consider trimming or adding new positions to keep any single stock under 30%."})
            if sectors_list and sectors_list[0]["weight_pct"] >= 55.0 and len(enriched) > 1:
                alerts.append({"tone": "warn", "title": f"Sector Concentration in {sectors_list[0]['sector']} ({sectors_list[0]['weight_pct']}%)", "detail": "Use Discovery Picks below to diversify into non-correlated NSE sectors."})
            for item in enriched:
                if item["margin_of_safety_pct"] <= -10.0:
                    alerts.append({"tone": "neg", "title": f"{item['symbol']} Trading Above Fair Value ({item['margin_of_safety_pct']:+.1f}% MoS)", "detail": f"Spot KES {item['current_price_kes']} vs Fair Value KES {item['fair_value_per_share_kes']}."})
                if item["payout_ratio_pct"] > 92.0:
                    alerts.append({"tone": "warn", "title": f"{item['symbol']} Very High Dividend Payout ({item['payout_ratio_pct']}%)", "detail": "Monitor earnings coverage for potential dividend normalization."})
            if port_div_yield_net >= KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"]:
                alerts.append({"tone": "pos", "title": f"Portfolio Cash Yield ({port_div_yield_net}%) Beats 364-Day T-Bill (7.65% Net)", "detail": "Your dividends alone outperform CBK T-Bills after 5% Resident WHT, before capital appreciation."})
            if port_mos >= 10.0:
                alerts.append({"tone": "pos", "title": f"Portfolio Undervalued by {port_mos:.1f}% vs Intrinsic Fair Value", "detail": f"Combined intrinsic value is KES {total_fair_value_kes:,.0f} vs current KES {total_value_kes:,.0f}."})
        else:
            alerts.append({"tone": "info", "title": "Add Your First Kenyan Stock Holding", "detail": "Enter your NSE stock ticker, shares, and average buy price to unlock live P&L, Snowflake analysis, dividend calendar, and benchmark tracking."})

        # Best & Worst Performers
        by_ret = sorted(enriched, key=lambda x: x["unrealized_pnl_pct"], reverse=True)
        best_holding = by_ret[0] if by_ret else None
        worst_holding = by_ret[-1] if len(by_ret) >= 2 else None

        # Holdings-Specific News & Dividend Announcements
        holdings_news: list[dict[str, Any]] = []
        holdings_actions: list[dict[str, Any]] = []
        if include_news and enriched:
            held_syms = {x["symbol"] for x in enriched}
            seen_ids: set[str] = set()
            for sym in list(held_syms)[:8]:
                try:
                    npack = self.kenya_stocks.get_company_news(sym, refresh=refresh_news, limit=4)
                    for it in npack.get("items", []):
                        hid = it.get("headline_id") or it.get("title")
                        if hid not in seen_ids:
                            seen_ids.add(hid)
                            holdings_news.append(it)
                    for act in npack.get("corporate_actions", []):
                        holdings_actions.append(act)
                except Exception:
                    continue
            holdings_news.sort(key=lambda x: str(x.get("published_at", "")), reverse=True)

        # Stock Discovery / Opportunity Radar ("What to Buy Next")
        discovery = self.get_discovery_picks(enriched=enriched, monthly_cal=monthly_cal, limit=8)

        return {
            "has_holdings": len(enriched) > 0,
            "holdings_count": len(enriched),
            "settings": settings,
            "summary": {
                "total_value_kes": round(total_value_kes, 2),
                "total_value_usd": round(total_value_kes / usdkes, 2),
                "usdkes": round(usdkes, 2),
                "total_cost_kes": round(total_cost_kes, 2),
                "total_fees_kes": round(total_fees_kes, 2),
                "unrealized_pnl_kes": unrealized_total_kes,
                "unrealized_pnl_pct": unrealized_total_pct,
                "realized_pnl_kes": realized_pnl_kes,
                "received_dividends_kes": received_divs_kes,
                "total_return_kes": total_return_kes,
                "total_return_pct": total_return_pct,
                "day_pnl_kes": round(total_day_pnl_kes, 2),
                "day_pnl_pct": day_pnl_pct,
                "twr_pct": perf["twr_pct"],
                "xirr_pct": xirr_pct,
                "best_performer": {"symbol": best_holding["symbol"], "pnl_pct": best_holding["unrealized_pnl_pct"], "pnl_kes": best_holding["unrealized_pnl_kes"]} if best_holding else None,
                "worst_performer": {"symbol": worst_holding["symbol"], "pnl_pct": worst_holding["unrealized_pnl_pct"], "pnl_kes": worst_holding["unrealized_pnl_kes"]} if worst_holding else None,
            },
            "valuation": {
                "portfolio_fair_value_kes": round(total_fair_value_kes, 2),
                "upside_pct": port_fv_upside,
                "margin_of_safety_pct": port_mos,
                "verdict": port_verdict,
                "weighted_pe": w_pe,
                "weighted_pb": w_pb,
                "weighted_roe_pct": w_roe,
            },
            "snowflake": port_sf,
            "performance": perf,
            "dividends": {
                "annual_gross_kes": round(annual_div_gross_kes, 2),
                "annual_net_kes": round(annual_div_net_kes, 2),
                "wht_rate_pct": round(wht_rate * 100.0, 1),
                "monthly_avg_net_kes": monthly_avg_net,
                "yield_gross_pct": port_div_yield_gross,
                "yield_net_pct": port_div_yield_net,
                "yield_on_cost_net_pct": port_yoc_net,
                "spread_vs_tbill_net_pct": round(port_div_yield_net - KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"], 2),
                "monthly_goal_kes": goal_mo,
                "goal_progress_pct": goal_pct,
                "received_logged_kes": received_divs_kes,
                "monthly_calendar": monthly_cal,
                "contributors": div_contributors,
            },
            "diversification": {
                "score": div_score,
                "sectors": sectors_list,
                "rebalance": rebalance_rows,
            },
            "alerts": alerts,
            "holdings": enriched,
            "transactions": txs[:40],
            "holdings_news": holdings_news[:18],
            "holdings_corporate_actions": holdings_actions[:10],
            "discovery": discovery,
            "updated_at": utc_now_iso(),
        }

    # ------------------------------------------------------------------
    # Stock Discovery & Opportunity Radar ("What Stock to Look Into Next")
    # ------------------------------------------------------------------
    def get_discovery_picks(
        self,
        *,
        enriched: list[dict[str, Any]] | None = None,
        monthly_cal: list[dict[str, Any]] | None = None,
        limit: int = 8,
    ) -> dict[str, Any]:
        """Analyze all 25 NSE stocks and surface high-conviction undervalued & growth ideas."""
        profiles = self.kenya_stocks.all_profiles()
        if enriched is None:
            raw = self.list_raw_holdings()
            held_syms = {h["symbol"] for h in raw}
            held_sectors = {profiles[h["symbol"]]["sector"] for h in raw if h["symbol"] in profiles}
        else:
            held_syms = {h["symbol"] for h in enriched}
            held_sectors = {h["sector"] for h in enriched}

        empty_div_months = {m["month"] for m in (monthly_cal or []) if m.get("net_kes", 0) <= 0}

        picks: list[dict[str, Any]] = []
        for sym in profiles:
            c = self.kenya_stocks.get_company_analysis(sym, include_news=False)
            sf = compute_stock_snowflake(c)
            fv = c["fair_value"]
            r = c["ratios"]
            h5 = next((x for x in c["multi_horizon"] if x["years"] == 5.0), None)
            cagr5 = _safe_float((h5 or {}).get("base", {}).get("total_cagr_pct"))
            mos = _safe_float(fv.get("margin_of_safety_pct"))
            net_y = _safe_float(r.get("dividend_yield_net_resident_pct"))
            ntm_eps_g = _safe_float(r.get("next_year_eps_growth_pct"))

            # Opportunity conviction score (0-100+)
            opp_score = (
                c["scorecard"]["total"] * 0.45
                + (sf["total"] / 30.0) * 25.0
                + max(-10.0, min(25.0, mos * 0.65))
                + max(0.0, min(15.0, cagr5 * 0.6))
            )

            tags: list[str] = []
            reasons: list[str] = []
            if mos >= 20.0:
                tags.append("DEEP VALUE")
                reasons.append(f"Trading {mos:.1f}% below intrinsic Fair Value (KES {fv['composite_kes']:.2f} vs spot KES {c['price_kes']:.2f})")
            elif mos >= 10.0:
                tags.append("UNDERVALUED")
                reasons.append(f"{mos:.1f}% Margin of Safety with {fv['upside_pct']:+.1f}% upside to Fair Value")

            if ntm_eps_g >= 11.0 or cagr5 >= 18.0:
                tags.append("GROWTH COMPOUNDER")
                reasons.append(f"Strong outlook: {ntm_eps_g:+.1f}% NTM EPS growth and {cagr5:+.1f}% projected 5Y total CAGR")

            if net_y >= KENYA_MACRO_BENCHMARKS["tbill_364d_net_pct"]:
                tags.append("BEATS T-BILL")
                reasons.append(f"Pays {net_y:.1f}% net dividend yield (after 5% WHT), beating the 364d T-Bill (7.65%)")

            is_new_sector = bool(held_sectors) and c["sector"] not in held_sectors
            if is_new_sector:
                opp_score += 8.0
                tags.append("PORTFOLIO DIVERSIFIER")
                reasons.append(f"Adds {c['sector']} exposure missing from your current portfolio")

            pay_months = [m for m, _, _ in _NSE_DIVIDEND_MONTHS.get(sym, [])]
            fills_gap = bool(empty_div_months) and any(m in empty_div_months for m in pay_months) and net_y >= 5.0
            if fills_gap and sym not in held_syms:
                opp_score += 5.0
                month_names = ", ".join(_MONTH_LABELS[m - 1] for m in pay_months if m in empty_div_months)
                tags.append("DIVIDEND BOOSTER")
                reasons.append(f"Fills empty passive-income month(s): {month_names}")

            already_owned = sym in held_syms
            if already_owned:
                opp_score -= 6.0  # Favor fresh discoveries slightly, while still surfacing top add-on buys

            if not tags:
                tags.append("QUALITY WATCH")
            if not reasons:
                reasons.append(f"Solid {c['scorecard']['total']}/100 quality score and {sf['total']}/30 Snowflake rating")

            picks.append(
                {
                    "symbol": sym,
                    "name": c["name"],
                    "sector": c["sector"],
                    "already_owned": already_owned,
                    "conviction_score": int(round(min(99.0, max(10.0, opp_score)))),
                    "signal": "ADD MORE" if already_owned else ("STRONG BUY IDEA" if mos >= 20 and sf["total"] >= 18 else "LOOK INTO"),
                    "tags": tags[:3],
                    "price_kes": c["price_kes"],
                    "fair_value_kes": fv["composite_kes"],
                    "margin_of_safety_pct": mos,
                    "upside_pct": fv["upside_pct"],
                    "target_5y_base_kes": h5["base"]["price_kes"] if h5 else None,
                    "cagr_5y_total_pct": cagr5,
                    "ntm_eps_growth_pct": ntm_eps_g,
                    "div_yield_net_pct": net_y,
                    "roe_pct": r["roe_pct"],
                    "snowflake_total": sf["total"],
                    "snowflake_axes": sf["axes"],
                    "why_look_into": " · ".join(reasons[:2]),
                }
            )

        picks.sort(key=lambda x: x["conviction_score"], reverse=True)
        return {
            "label": "Stock Discovery & Opportunity Radar",
            "terminology_note": "Industry names: Stock Discovery, Opportunity Radar, Conviction Picks, Alpha Screener & Portfolio Gap Recommendations.",
            "count": min(limit, len(picks)),
            "picks": picks[:limit],
        }
