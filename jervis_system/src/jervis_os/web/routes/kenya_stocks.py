"""Modular FastAPI Router for Kenyan Stocks Research, Portfolio Tracking & Discovery (NSE 1000x Suite)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ...terminal.kenya_portfolio import compute_stock_snowflake

if TYPE_CHECKING:
    from ...engine.supervisor import JervisSupervisor


class KenyaProjectionPayload(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=12)
    horizon_years: float = Field(default=5.0, ge=0.25, le=10.0)
    rev_growth_pct: float | None = Field(default=None, ge=-20.0, le=50.0)
    net_margin_pct: float | None = Field(default=None, ge=0.5, le=70.0)
    exit_multiple: float | None = Field(default=None, ge=0.1, le=60.0)
    multiple_type: str = Field(default="PE", pattern="^(PE|PB|pe|pb)$")
    share_change_pct: float = Field(default=0.0, ge=-5.0, le=10.0)
    payout_ratio_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    reinvest_dividends: bool = True
    resident_wht: bool = True


class KenyaCompoundPayload(BaseModel):
    initial_kes: float = Field(default=100_000.0, ge=0.0, le=1_000_000_000.0)
    monthly_kes: float = Field(default=20_000.0, ge=0.0, le=100_000_000.0)
    years: int = Field(default=10, ge=1, le=30)
    annual_return_pct: float = Field(default=16.0, ge=0.0, le=50.0)
    variance_pct: float = Field(default=4.0, ge=0.0, le=15.0)
    tbill_net_pct: float | None = Field(default=None, ge=0.0, le=30.0)
    mmf_net_pct: float | None = Field(default=None, ge=0.0, le=30.0)


class KenyaHoldingUpsertPayload(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=12)
    shares: float = Field(..., gt=0.0, le=100_000_000.0)
    avg_buy_price_kes: float = Field(..., gt=0.0, le=100_000.0)
    purchase_date: str | None = Field(default=None, max_length=24)
    include_nse_fees: bool = True
    target_weight_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    notes: str = Field(default="", max_length=240)
    mode: str = Field(default="buy", pattern="^(buy|replace)$")


class KenyaHoldingPatchPayload(BaseModel):
    shares: float | None = Field(default=None, gt=0.0, le=100_000_000.0)
    avg_buy_price_kes: float | None = Field(default=None, gt=0.0, le=100_000.0)
    purchase_date: str | None = Field(default=None, max_length=24)
    target_weight_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    notes: str | None = Field(default=None, max_length=240)


class KenyaSellPayload(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=12)
    shares: float = Field(..., gt=0.0, le=100_000_000.0)
    sell_price_kes: float = Field(..., gt=0.0, le=100_000.0)
    tx_date: str | None = Field(default=None, max_length=24)
    include_nse_fees: bool = True
    notes: str = Field(default="", max_length=240)


class KenyaDividendLogPayload(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=12)
    gross_amount_kes: float = Field(..., gt=0.0, le=100_000_000.0)
    tx_date: str | None = Field(default=None, max_length=24)
    resident_wht: bool | None = None
    notes: str = Field(default="", max_length=240)


class KenyaPortfolioSettingsPayload(BaseModel):
    monthly_dividend_goal_kes: float | None = Field(default=None, ge=0.0, le=100_000_000.0)
    resident_wht: bool | None = None
    default_benchmark: str | None = Field(default=None, max_length=16)


def build_kenya_stocks_router(supervisor: JervisSupervisor) -> APIRouter:
    router = APIRouter(prefix="/api/kenya-stocks", tags=["kenya-stocks"])

    @router.get("/macro")
    def api_kenya_macro() -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.kenya_stocks.get_kenya_macro_context()}

    @router.get("/symbols")
    def api_kenya_symbols() -> dict[str, Any]:
        items = supervisor.terminal.kenya_stocks.list_symbols()
        return {"ok": True, "count": len(items), "symbols": items}

    @router.get("/ipos")
    def api_kenya_ipos() -> dict[str, Any]:
        items = supervisor.terminal.kenya_stocks.list_ipos()
        return {"ok": True, "count": len(items), "ipos": items}

    @router.post("/sync-universe")
    def api_kenya_sync_universe(force: bool = Query(default=True)) -> dict[str, Any]:
        data = supervisor.terminal.kenya_stocks.sync_nse_universe_and_detect_ipos(force=force)
        return {"ok": True, **data}

    @router.get("/screener")
    def api_kenya_screener(
        sector: str = Query(default="ALL"),
        sort_by: str = Query(default="score"),
        undervalued_only: bool = Query(default=False),
        beat_tbill_only: bool = Query(default=False),
        ipos_only: bool = Query(default=False),
        search: str = Query(default=""),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.kenya_stocks.get_screener(
                sector=sector,
                sort_by=sort_by,
                undervalued_only=undervalued_only,
                beat_tbill_only=beat_tbill_only,
                ipos_only=ipos_only,
                search=search,
            ),
        }

    @router.get("/company/{symbol}")
    def api_kenya_company(
        symbol: str,
        include_news: bool = Query(default=True),
        refresh_news: bool = Query(default=False),
    ) -> dict[str, Any]:
        try:
            data = supervisor.terminal.kenya_stocks.get_company_analysis(
                symbol,
                include_news=include_news,
                refresh_news=refresh_news,
            )
            data["snowflake"] = compute_stock_snowflake(data)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"ok": True, **data}

    @router.get("/news")
    def api_kenya_news(
        symbol: str | None = Query(default=None),
        refresh: bool = Query(default=False),
        limit: int = Query(default=20, ge=1, le=50),
    ) -> dict[str, Any]:
        if symbol and symbol.strip():
            try:
                data = supervisor.terminal.kenya_stocks.get_company_news(
                    symbol.strip(),
                    refresh=refresh,
                    limit=limit,
                )
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            return {"ok": True, **data}
        return {
            "ok": True,
            **supervisor.terminal.kenya_stocks.get_market_news(refresh=refresh, limit=limit),
        }

    @router.post("/project")
    def api_kenya_project(body: KenyaProjectionPayload) -> dict[str, Any]:
        try:
            data = supervisor.terminal.kenya_stocks.run_projection(
                symbol=body.symbol,
                horizon_years=body.horizon_years,
                rev_growth_pct=body.rev_growth_pct,
                net_margin_pct=body.net_margin_pct,
                exit_multiple=body.exit_multiple,
                multiple_type=body.multiple_type,
                share_change_pct=body.share_change_pct,
                payout_ratio_pct=body.payout_ratio_pct,
                reinvest_dividends=body.reinvest_dividends,
                resident_wht=body.resident_wht,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"ok": True, **data}

    @router.get("/compare")
    def api_kenya_compare(symbols: str = Query(default="SCOM,EQTY,KCB")) -> dict[str, Any]:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        return {"ok": True, **supervisor.terminal.kenya_stocks.compare_stocks(sym_list)}

    @router.post("/compound")
    def api_kenya_compound(body: KenyaCompoundPayload) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.kenya_stocks.run_compound_calculator(
                initial_kes=body.initial_kes,
                monthly_kes=body.monthly_kes,
                years=body.years,
                annual_return_pct=body.annual_return_pct,
                variance_pct=body.variance_pct,
                tbill_net_pct=body.tbill_net_pct,
                mmf_net_pct=body.mmf_net_pct,
            ),
        }

    @router.get("/fees")
    def api_kenya_fees(
        amount_kes: float = Query(default=50_000.0, gt=0.0, le=1_000_000_000.0),
        share_price_kes: float = Query(default=32.85, gt=0.0, le=100_000.0),
        include_proposed_cdsc_hike: bool = Query(default=False),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.kenya_stocks.compute_nse_trade_fees(
                amount_kes=amount_kes,
                share_price_kes=share_price_kes,
                include_proposed_cdsc_hike=include_proposed_cdsc_hike,
            ),
        }

    @router.get("/glossary")
    def api_kenya_glossary() -> dict[str, Any]:
        return {"ok": True, "items": supervisor.terminal.kenya_stocks.get_metric_glossary()}

    # ------------------------------------------------------------------
    # Kenyan Stock Portfolio Tracker, Benchmarks, Dividends & Discovery
    # ------------------------------------------------------------------
    @router.get("/portfolio")
    def api_kenya_portfolio(
        benchmark: str = Query(default="NASI"),
        range_key: str = Query(default="6M", alias="range"),
        include_news: bool = Query(default=True),
        refresh_news: bool = Query(default=False),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.kenya_portfolio.get_portfolio_dashboard(
                benchmark=benchmark,
                range_key=range_key,
                include_news=include_news,
                refresh_news=refresh_news,
            ),
        }

    @router.post("/portfolio/holdings")
    def api_kenya_portfolio_add(body: KenyaHoldingUpsertPayload) -> dict[str, Any]:
        try:
            res = supervisor.terminal.kenya_portfolio.add_or_buy_holding(
                symbol=body.symbol,
                shares=body.shares,
                avg_buy_price_kes=body.avg_buy_price_kes,
                purchase_date=body.purchase_date,
                include_nse_fees=body.include_nse_fees,
                target_weight_pct=body.target_weight_pct,
                notes=body.notes,
                mode=body.mode,
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "result": res,
            "portfolio": supervisor.terminal.kenya_portfolio.get_portfolio_dashboard(include_news=False),
        }

    @router.patch("/portfolio/holdings/{holding_id}")
    def api_kenya_portfolio_edit(holding_id: str, body: KenyaHoldingPatchPayload) -> dict[str, Any]:
        try:
            res = supervisor.terminal.kenya_portfolio.edit_holding(
                holding_id,
                shares=body.shares,
                avg_buy_price_kes=body.avg_buy_price_kes,
                purchase_date=body.purchase_date,
                target_weight_pct=body.target_weight_pct,
                notes=body.notes,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "result": res,
            "portfolio": supervisor.terminal.kenya_portfolio.get_portfolio_dashboard(include_news=False),
        }

    @router.delete("/portfolio/holdings/{holding_id}")
    def api_kenya_portfolio_delete(holding_id: str) -> dict[str, Any]:
        deleted = supervisor.terminal.kenya_portfolio.delete_holding(holding_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Holding not found: {holding_id}")
        return {
            "ok": True,
            "deleted": True,
            "portfolio": supervisor.terminal.kenya_portfolio.get_portfolio_dashboard(include_news=False),
        }

    @router.post("/portfolio/sell")
    def api_kenya_portfolio_sell(body: KenyaSellPayload) -> dict[str, Any]:
        try:
            res = supervisor.terminal.kenya_portfolio.sell_holding(
                symbol=body.symbol,
                shares=body.shares,
                sell_price_kes=body.sell_price_kes,
                tx_date=body.tx_date,
                include_nse_fees=body.include_nse_fees,
                notes=body.notes,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "result": res,
            "portfolio": supervisor.terminal.kenya_portfolio.get_portfolio_dashboard(include_news=False),
        }

    @router.post("/portfolio/dividend")
    def api_kenya_portfolio_dividend(body: KenyaDividendLogPayload) -> dict[str, Any]:
        try:
            res = supervisor.terminal.kenya_portfolio.record_dividend(
                symbol=body.symbol,
                gross_amount_kes=body.gross_amount_kes,
                tx_date=body.tx_date,
                resident_wht=body.resident_wht,
                notes=body.notes,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "result": res,
            "portfolio": supervisor.terminal.kenya_portfolio.get_portfolio_dashboard(include_news=False),
        }

    @router.patch("/portfolio/settings")
    def api_kenya_portfolio_settings(body: KenyaPortfolioSettingsPayload) -> dict[str, Any]:
        settings = supervisor.terminal.kenya_portfolio.update_settings(
            monthly_dividend_goal_kes=body.monthly_dividend_goal_kes,
            resident_wht=body.resident_wht,
            default_benchmark=body.default_benchmark,
        )
        return {"ok": True, "settings": settings}

    @router.get("/discovery")
    def api_kenya_discovery(limit: int = Query(default=10, ge=3, le=25)) -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.kenya_portfolio.get_discovery_picks(limit=limit)}

    return router
