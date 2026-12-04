"""Nightly 'Dreaming' Consolidation Routine (Hermes + FinAgent Dual-Level Reflection).

Runs automatically at UTC midnight rollover (or on-demand):
  1. Reviews the day's closed trades, MAE/MFE givebacks, slippage outliers, and Autopilot actions.
  2. Clusters recurring patterns into durable `DREAM_LESSON` entries in SQLite FTS5 Episodic Memory.
  3. Queues structured Challenger hypotheses for the Weekend Evolution Gauntlet.
  4. Optionally enriches the plain-English narrative via Gemini/OpenAI when API key is configured,
     while keeping every numeric metric and hypothesis strictly deterministic.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..domain.models import utc_now_iso
from ..intelligence.excursion import analyze_excursions
from ..memory.episodic_store import EpisodicMemoryStore, MemoryEpisode


@dataclass(slots=True)
class DreamReport:
    report_id: str
    date_str: str
    trades_reviewed: int
    wins: int
    losses: int
    net_pnl_usd: float
    total_r: float
    distilled_lessons: list[str] = field(default_factory=list)
    challenger_hypotheses: list[dict[str, Any]] = field(default_factory=list)
    autopilot_actions_count: int = 0
    narrative: str = ""
    provider: str = "deterministic"
    generated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "date_str": self.date_str,
            "trades_reviewed": self.trades_reviewed,
            "wins": self.wins,
            "losses": self.losses,
            "net_pnl_usd": round(self.net_pnl_usd, 2),
            "total_r": round(self.total_r, 2),
            "distilled_lessons": list(self.distilled_lessons),
            "challenger_hypotheses": list(self.challenger_hypotheses),
            "autopilot_actions_count": self.autopilot_actions_count,
            "narrative": self.narrative,
            "provider": self.provider,
            "generated_at": self.generated_at,
        }


class NightlyDreamer:
    """Consolidates daily trading telemetry into durable episodic lessons and hypotheses."""

    def __init__(self, *, memory: EpisodicMemoryStore) -> None:
        self.memory = memory
        self._last_report: DreamReport | None = None

    @property
    def last_report(self) -> DreamReport | None:
        return self._last_report

    def consolidate_day(
        self,
        *,
        date_str: str,
        closed_trades: Sequence[dict[str, Any]],
        autopilot_actions: Sequence[dict[str, Any]],
        allow_llm_enrichment: bool = True,
    ) -> DreamReport:
        """Synthesize daily trades + autopilot actions into durable FTS5 memory lessons."""
        day_trades = [
            t for t in closed_trades if str(t.get("close_time", "")).startswith(date_str)
        ]
        # If no trades closed strictly on date_str, still inspect recent trades for trend insights
        eval_trades = day_trades if day_trades else list(closed_trades[:40])

        wins = sum(1 for t in day_trades if float(t.get("net_pnl", 0.0)) > 1e-2)
        losses = sum(1 for t in day_trades if float(t.get("net_pnl", 0.0)) < -1e-2)
        net_pnl = sum(float(t.get("net_pnl", 0.0)) for t in day_trades)
        total_r = sum(float(t.get("r_multiple", 0.0)) for t in day_trades)

        lessons: list[str] = []
        hypotheses: list[dict[str, Any]] = []

        # Group by bot for recurring pattern mining
        by_bot: dict[str, list[dict[str, Any]]] = {}
        for tr in eval_trades:
            by_bot.setdefault(str(tr.get("bot_id", "unknown")), []).append(tr)

        for bot_id, b_trades in sorted(by_bot.items()):
            exc = analyze_excursions(bot_id, b_trades)
            givebacks = sum(
                1 for t in b_trades if "EARLY_GIVEBACK" in list(t.get("mistake_tags", []))
            )
            high_slips = sum(
                1 for t in b_trades if "HIGH_SLIPPAGE" in list(t.get("mistake_tags", []))
            )

            # Check regime performance clusters
            by_regime: dict[str, list[float]] = {}
            for t in b_trades:
                reg = str(t.get("regime_at_entry", "UNKNOWN"))
                by_regime.setdefault(reg, []).append(float(t.get("r_multiple", 0.0)))

            for reg, r_vals in by_regime.items():
                if len(r_vals) >= 3:
                    avg_r = sum(r_vals) / len(r_vals)
                    if avg_r <= -0.35:
                        lesson = (
                            f"{bot_id} underperformed in {reg} ({avg_r:+.2f}R avg across {len(r_vals)} trades); "
                            "Contextual Bandit will continue discounting allocation in this regime."
                        )
                        lessons.append(lesson)
                        self.memory.record(
                            MemoryEpisode(
                                episode_id=f"dream_{date_str}_{bot_id}_{reg}",
                                kind="DREAM_LESSON",
                                bot_id=bot_id,
                                canonical_symbol="PORTFOLIO",
                                regime=reg,
                                title=f"Regime Drag Detected: {bot_id} in {reg}",
                                content=f"Avg R={avg_r:+.2f} over {len(r_vals)} trades on {date_str}",
                                lesson=lesson,
                                tags=["DREAM", "REGIME_DRAG", reg],
                                importance=0.82,
                            )
                        )
                    elif avg_r >= 0.65:
                        lesson = (
                            f"{bot_id} excelled in {reg} ({avg_r:+.2f}R avg across {len(r_vals)} trades); "
                            "reinforces Bandit overweighting during similar setups."
                        )
                        lessons.append(lesson)
                        self.memory.record(
                            MemoryEpisode(
                                episode_id=f"dream_{date_str}_{bot_id}_{reg}_edge",
                                kind="DREAM_LESSON",
                                bot_id=bot_id,
                                canonical_symbol="PORTFOLIO",
                                regime=reg,
                                title=f"Confirmed Regime Edge: {bot_id} in {reg}",
                                content=f"Avg R={avg_r:+.2f} over {len(r_vals)} trades on {date_str}",
                                lesson=lesson,
                                tags=["DREAM", "CONFIRMED_EDGE", reg],
                                importance=0.75,
                            )
                        )

            if givebacks >= 2:
                lesson = (
                    f"{bot_id} recorded {givebacks} early MFE givebacks (median capture "
                    f"{exc.median_mfe_capture * 100:.0f}%); queued tighter Profit-Lock/Trail hypothesis."
                )
                lessons.append(lesson)
                self.memory.record(
                    MemoryEpisode(
                        episode_id=f"dream_{date_str}_{bot_id}_giveback",
                        kind="DREAM_LESSON",
                        bot_id=bot_id,
                        canonical_symbol="PORTFOLIO",
                        regime="ALL",
                        title=f"MFE Giveback Pattern: {bot_id}",
                        content=f"{givebacks} givebacks, capture={exc.median_mfe_capture * 100:.0f}%",
                        lesson=lesson,
                        tags=["DREAM", "EARLY_GIVEBACK", "MFE"],
                        importance=0.80,
                    )
                )

            if high_slips >= 2 or exc.tca_drag_alert:
                lesson = (
                    f"TCA alert on {bot_id}: avg slippage {exc.avg_slippage_pips:.2f} pips; "
                    "separate execution drag from strategy edge before demoting."
                )
                lessons.append(lesson)
                self.memory.record(
                    MemoryEpisode(
                        episode_id=f"dream_{date_str}_{bot_id}_tca",
                        kind="TCA_ANOMALY",
                        bot_id=bot_id,
                        canonical_symbol="PORTFOLIO",
                        regime="ALL",
                        title=f"Execution Slippage Drag: {bot_id}",
                        content=f"Avg slippage {exc.avg_slippage_pips:.2f} pips across {len(b_trades)} trades",
                        lesson=lesson,
                        tags=["DREAM", "TCA", "SLIPPAGE"],
                        importance=0.85,
                    )
                )

            for sug in exc.suggestions:
                hypotheses.append(
                    {
                        "bot_id": bot_id,
                        "param_name": sug.param_name,
                        "direction": sug.direction,
                        "delta": sug.delta,
                        "rationale": sug.rationale,
                    }
                )

        if not lessons:
            lessons.append(
                f"Session {date_str} closed cleanly ({len(day_trades)} trades, {net_pnl:+.2f} USD); "
                "all strategies operating within baseline statistical envelopes."
            )

        self.memory.export_memory_md()

        narrative = (
            f"Nightly Consolidation ({date_str}): reviewed {len(day_trades)} closed trade(s) "
            f"({wins}W/{losses}L, Net {net_pnl:+.2f} USD, {total_r:+.2f}R) and "
            f"{len(autopilot_actions)} autonomous action(s). Distilled {len(lessons)} lesson(s) "
            f"into FTS5 memory and queued {len(hypotheses)} bounded Weekend Evolution hypothesis(es)."
        )
        provider = "deterministic"

        if allow_llm_enrichment:
            enriched, llm_provider = self._maybe_enrich_narrative(
                date_str=date_str,
                stats={
                    "trades": len(day_trades),
                    "wins": wins,
                    "losses": losses,
                    "net_pnl_usd": round(net_pnl, 2),
                    "total_r": round(total_r, 2),
                    "lessons": lessons[:5],
                    "hypotheses": hypotheses[:4],
                },
            )
            if enriched:
                narrative = enriched
                provider = llm_provider

        report = DreamReport(
            report_id=f"drm_{uuid.uuid4().hex[:10]}",
            date_str=date_str,
            trades_reviewed=len(day_trades),
            wins=wins,
            losses=losses,
            net_pnl_usd=net_pnl,
            total_r=total_r,
            distilled_lessons=lessons,
            challenger_hypotheses=hypotheses,
            autopilot_actions_count=len(autopilot_actions),
            narrative=narrative,
            provider=provider,
        )
        self._last_report = report
        return report

    @staticmethod
    def _maybe_enrich_narrative(
        *, date_str: str, stats: dict[str, Any]
    ) -> tuple[str, str]:
        """Optional Gemini/OpenAI narrative polish — gracefully falls back to deterministic."""
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not gemini_key and not openai_key:
            return "", "deterministic"

        prompt = (
            "Summarize this autonomous trading system's daily consolidation in 3 concise, "
            "plain-English sentences for the portfolio owner. Do not invent numbers.\n"
            f"Date: {date_str}\nData: {json.dumps(stats)}"
        )
        try:
            if gemini_key:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"gemini-2.0-flash:generateContent?key={gemini_key}"
                )
                resp = httpx.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                    timeout=8.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    txt = str(
                        data["candidates"][0]["content"]["parts"][0]["text"]
                    ).strip()
                    if txt:
                        return txt, "gemini"
            elif openai_key:
                resp = httpx.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {openai_key}"},
                    json={
                        "model": "gpt-4o-mini",
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 180,
                    },
                    timeout=8.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    txt = str(data["choices"][0]["message"]["content"]).strip()
                    if txt:
                        return txt, "openai"
        except Exception:
            pass
        return "", "deterministic"
