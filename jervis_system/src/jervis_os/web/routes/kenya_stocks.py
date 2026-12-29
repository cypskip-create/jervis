"""Modular FastAPI Router for Kenyan Stocks Research (NSE 1000x Suite)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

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


def build_kenya_stocks_router(supervisor: JervisSupervisor) -> APIRouter:
    router = APIRouter(prefix="/api/kenya-stocks", tags=["kenya-stocks"])

    @router.get("/macro")
    def api_kenya_macro() -> dict[str, Any]:
        return {"ok": True, **supervisor.terminal.kenya_stocks.get_kenya_macro_context()}

    @router.get("/symbols")
    def api_kenya_symbols() -> dict[str, Any]:
        items = supervisor.terminal.kenya_stocks.list_symbols()
        return {"ok": True, "count": len(items), "symbols": items}

    @router.get("/screener")
    def api_kenya_screener(
        sector: str = Query(default="ALL"),
        sort_by: str = Query(default="score"),
        undervalued_only: bool = Query(default=False),
        beat_tbill_only: bool = Query(default=False),
        search: str = Query(default=""),
    ) -> dict[str, Any]:
        return {
            "ok": True,
            **supervisor.terminal.kenya_stocks.get_screener(
                sector=sector,
                sort_by=sort_by,
                undervalued_only=undervalued_only,
                beat_tbill_only=beat_tbill_only,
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

    return router
