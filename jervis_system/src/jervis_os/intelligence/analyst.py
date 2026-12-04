"""Safe-Mode AI Desk Analyst — Strictly Read-Only Quantitative & Optional LLM Advisory Engine.

Architectural Guardrail:
  This module has ZERO access to venues, execution, or order routing. It consumes only a
  read-only state snapshot and emits structured diagnostic briefings and operator-reviewable
  recommendations. Never places orders or modifies risk limits autonomously.
"""

from __future__ import annotations

import os
import uuid
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import httpx

from ..domain.models import utc_now_iso


class DeskPosture(StrEnum):
    RISK_ON = "RISK_ON"
    BALANCED = "BALANCED"
    DEFENSIVE = "DEFENSIVE"
    CAPITAL_PRESERVATION = "CAPITAL_PRESERVATION"


@dataclass(slots=True)
class DeskRecommendation:
    action_id: str
    priority: str  # "HIGH" | "MEDIUM" | "LOW"
    title: str
    rationale: str
    suggested_command: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_id": self.action_id,
            "priority": self.priority,
            "title": self.title,
            "rationale": self.rationale,
            "suggested_command": self.suggested_command,
        }


@dataclass(slots=True)
class DeskBriefing:
    briefing_id: str
    provider: str  # "deterministic_quant" | "gemini_enriched" | "llm_enriched"
    posture: DeskPosture
    confidence: float
    headline: str
    executive_summary: str
    key_findings: list[str] = field(default_factory=list)
    recommendations: list[DeskRecommendation] = field(default_factory=list)
    llm_note: str = ""
    generated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "briefing_id": self.briefing_id,
            "provider": self.provider,
            "posture": self.posture.value,
            "confidence": round(self.confidence, 2),
            "headline": self.headline,
            "executive_summary": self.executive_summary,
            "key_findings": list(self.key_findings),
            "recommendations": [r.to_dict() for r in self.recommendations],
            "llm_note": self.llm_note,
            "generated_at": self.generated_at,
        }


class SafeDeskAnalyst:
    """Generates structured Desk Briefings with deterministic quant baseline + optional LLM narrative."""

    def __init__(
        self,
        *,
        gemini_api_key: str | None = None,
        llm_api_key: str | None = None,
        llm_base_url: str | None = None,
        llm_model: str | None = None,
    ) -> None:
        self._gemini_key = (
            gemini_api_key
            if gemini_api_key is not None
            else os.environ.get("JERVIS_GEMINI_API_KEY", "").strip()
        )
        self._llm_key = (
            llm_api_key
            if llm_api_key is not None
            else os.environ.get("JERVIS_LLM_API_KEY", "").strip()
        )
        self._llm_base_url = (
            llm_base_url
            or os.environ.get("JERVIS_LLM_BASE_URL", "https://api.openai.com/v1").strip()
        )
        self._llm_model = llm_model or os.environ.get("JERVIS_LLM_MODEL", "gpt-4o-mini").strip()

    def status_summary(self) -> dict[str, Any]:
        llm_mode = (
            "gemini_rest"
            if self._gemini_key
            else ("openai_compatible" if self._llm_key else "deterministic_only")
        )
        return {
            "mode": "READ_ONLY_ADVISORY",
            "execution_authority": False,
            "llm_provider": llm_mode,
            "llm_configured": bool(self._gemini_key or self._llm_key),
        }

    def generate_briefing(
        self,
        state_snapshot: dict[str, Any],
        *,
        allow_llm_call: bool = False,
    ) -> DeskBriefing:
        """Analyze live portfolio, regimes, drift, news, and scanner bottlenecks into a DeskBriefing."""
        sys_info = state_snapshot.get("system", {})
        acct = state_snapshot.get("account", {})
        health = state_snapshot.get("health", {})
        policy = state_snapshot.get("policy", {})
        alerts = state_snapshot.get("alerts", [])
        ops = state_snapshot.get("ops", {})
        intel = state_snapshot.get("intelligence", {})
        scans = state_snapshot.get("scanner_feed", [])

        mode = str(sys_info.get("mode", "RUNNING"))
        dd_pct = float(health.get("drawdown_pct", 0.0))
        daily_loss = float(health.get("daily_loss_pct", 0.0))
        max_dd = float(policy.get("max_drawdown_pct", 8.0))
        throttle_mult = float(health.get("throttle", {}).get("multiplier", 1.0))
        exposure = health.get("exposure", {})
        open_risk = float(exposure.get("total_open_risk_pct", 0.0))
        blocked_cur = list(exposure.get("blocked_currencies", []))

        wd_state = str(ops.get("watchdog", {}).get("state", "HEALTHY"))
        news = ops.get("news", {})
        news_blackouts = list(news.get("blackout_currencies", []))
        next_red = news.get("next_high_impact")

        regimes = intel.get("symbol_regimes", {})
        dom_regime = str(intel.get("portfolio_regime", "UNKNOWN"))
        drifts = intel.get("bot_drifts", {})

        findings: list[str] = []
        recs: list[DeskRecommendation] = []
        risk_score = 0  # higher -> more defensive posture

        # 1. Operational & Mode Health
        if mode in ("HALTED_RISK", "EMERGENCY_FLATTEN"):
            risk_score += 4
            findings.append(f"System is currently in {mode}: {sys_info.get('mode_reason', '')}")
            recs.append(
                DeskRecommendation(
                    action_id="review_halt",
                    priority="HIGH",
                    title=f"Audit root cause before resuming from {mode}",
                    rationale="Verify open positions are flat and review recent audit events before issuing /resume.",
                    suggested_command="/alerts",
                )
            )
        if wd_state != "HEALTHY":
            risk_score += 2 if wd_state == "DEGRADED" else 4
            findings.append(
                f"24/7 Watchdog is {wd_state}: {ops.get('watchdog', {}).get('fail_safe_reason', '')}"
            )
            recs.append(
                DeskRecommendation(
                    action_id="inspect_watchdog",
                    priority="HIGH",
                    title="Inspect degraded Watchdog health probes",
                    rationale="Resolve stale bot heartbeats or venue disconnect before expanding risk.",
                    suggested_command="/status",
                )
            )

        # 2. Naked Positions / Critical Safety Alerts
        crit_alerts = [a for a in alerts if a.get("severity") == "CRITICAL"]
        if crit_alerts:
            risk_score += 3
            codes = sorted({str(a.get("code", "")) for a in crit_alerts})
            findings.append(
                f"{len(crit_alerts)} CRITICAL safety alert(s) active: {', '.join(codes)}."
            )
            if "MISSING_SL" in codes:
                recs.append(
                    DeskRecommendation(
                        action_id="close_naked",
                        priority="HIGH",
                        title="Immediately protect or close naked position(s) missing SL",
                        rationale="Unprotected positions carry unbounded tail risk outside the Portfolio Risk Governor.",
                        suggested_command="/positions",
                    )
                )

        # 3. Drawdown & Currency Concentration
        if dd_pct >= max_dd * 0.5 or throttle_mult < 1.0:
            risk_score += 2
            findings.append(
                f"Portfolio drawdown at {dd_pct:.2f}% (throttle {throttle_mult:.2f}x); daily loss {daily_loss:.2f}%."
            )
        else:
            findings.append(
                f"Equity ${float(acct.get('equity', 0.0)):,.2f} with low drawdown ({dd_pct:.2f}%) and open risk {open_risk:.2f}%."
            )

        if blocked_cur:
            risk_score += 1
            findings.append(
                f"Cross-bot currency exposure cap reached on: {', '.join(blocked_cur)}."
            )
            recs.append(
                DeskRecommendation(
                    action_id="watch_currency_cap",
                    priority="MEDIUM",
                    title=f"Avoid stacking additional {', '.join(blocked_cur)} directional bets",
                    rationale="Portfolio Risk Governor is actively blocking additional same-currency correlation risk.",
                    suggested_command="/risk",
                )
            )

        # 4. Macro News Horizon
        if news_blackouts:
            risk_score += 2
            findings.append(
                f"High-impact macro news blackout ACTIVE for {', '.join(news_blackouts)}."
            )
            recs.append(
                DeskRecommendation(
                    action_id="respect_news_blackout",
                    priority="MEDIUM",
                    title=f"Stand aside on {', '.join(news_blackouts)} pairs until post-release spread normalizes",
                    rationale="Centralized News Hub is blocking fresh entries across all bots.",
                    suggested_command="/news",
                )
            )
        elif isinstance(next_red, dict):
            mins = next_red.get("minutes_until")
            if isinstance(mins, (int, float)) and 0 <= mins <= 120:
                risk_score += 1
                findings.append(
                    f"Upcoming red-folder catalyst: {next_red.get('currency')} {next_red.get('title')} in {mins:.0f}m."
                )

        # 5. Market Regime Synthesis
        shock_syms = [s for s, st in regimes.items() if st.get("regime") == "HIGH_VOL_SHOCK"]
        chop_syms = [s for s, st in regimes.items() if st.get("regime") == "RANGING_CHOP"]
        trend_syms = [s for s, st in regimes.items() if st.get("regime") == "TRENDING_CLEAN"]
        if shock_syms:
            risk_score += 2
            findings.append(
                f"HIGH_VOL_SHOCK detected on {', '.join(sorted(shock_syms))} — M1 scalping auto-suppressed."
            )
            recs.append(
                DeskRecommendation(
                    action_id="pause_scalper_shock",
                    priority="HIGH",
                    title="Keep M1 scalper paused during volatility shock",
                    rationale="ATR expansion >2.1x sweeps tight M1 stops; trend swing bots should trade at reduced size.",
                    suggested_command="/bot forex_scalper off",
                )
            )
        elif chop_syms and len(chop_syms) >= len(trend_syms):
            risk_score += 1
            findings.append(
                f"Choppy range conditions dominate ({len(chop_syms)} ranging vs {len(trend_syms)} trending symbols)."
            )
        elif trend_syms:
            findings.append(
                f"Constructive trending regime across {len(trend_syms)} symbol(s): {', '.join(sorted(trend_syms)[:5])}."
            )

        # 6. Strategy Drift / Shadow Mode Analysis
        shadow_bots = [b for b, d in drifts.items() if d.get("shadow_mode")]
        decay_bots = [b for b, d in drifts.items() if d.get("status") == "DECAYING"]
        if shadow_bots:
            risk_score += 2
            findings.append(
                f"Bot(s) in SHADOW MODE (0.00x live capital): {', '.join(sorted(shadow_bots))}."
            )
            recs.append(
                DeskRecommendation(
                    action_id="review_shadow_bot",
                    priority="HIGH",
                    title=f"Audit decaying bot(s): {', '.join(sorted(shadow_bots))}",
                    rationale="CUSUM drift monitor auto-demoted live allocation to stop alpha bleed. Review recent R-multiples before promoting.",
                    suggested_command="/status",
                )
            )
        elif decay_bots:
            risk_score += 1
            findings.append(
                f"Alpha decay warning on {', '.join(sorted(decay_bots))} (throttled to 0.50x)."
            )

        # 7. Top "Why No Trade?" Bottleneck
        skip_reasons = Counter(
            str(s.get("reason_code", ""))
            for s in scans[:40]
            if s.get("action") in ("SKIP", "BLOCKED_BY_GOVERNOR")
        )
        if skip_reasons:
            top_code, top_cnt = skip_reasons.most_common(1)[0]
            findings.append(f"Primary scanner filter over recent scans: {top_code} ({top_cnt}x).")

        # Compute Posture & Executive Summary
        if risk_score >= 5:
            posture = DeskPosture.CAPITAL_PRESERVATION
            headline = "Capital Preservation Mode — Multiple Risk or Operational Guards Active"
        elif risk_score >= 3:
            posture = DeskPosture.DEFENSIVE
            headline = f"Defensive Posture — {dom_regime} / Elevated Risk Constraints"
        elif risk_score >= 1:
            posture = DeskPosture.BALANCED
            headline = f"Balanced Execution — Active Guardrails Monitoring {dom_regime}"
        else:
            posture = DeskPosture.RISK_ON
            headline = f"Constructive Desk Conditions — {dom_regime} With Clean Risk Envelope"

        if not recs:
            recs.append(
                DeskRecommendation(
                    action_id="steady_state",
                    priority="LOW",
                    title="Maintain standard autonomous allocation",
                    rationale="Portfolio risk envelope, watchdog probes, regimes, and strategy drift metrics are all healthy.",
                    suggested_command="/status",
                )
            )

        summary = (
            f"Desk posture is {posture.value} (dominant regime: {dom_regime}, mode: {mode}, "
            f"watchdog: {wd_state}). Equity stands at ${float(acct.get('equity', 0.0)):,.2f} with "
            f"{dd_pct:.2f}% peak drawdown, {open_risk:.2f}% open risk, and {len(alerts)} active alert(s)."
        )

        provider = "deterministic_quant"
        llm_note = ""
        if allow_llm_call and (self._gemini_key or self._llm_key):
            enriched_provider, enriched_text = self._try_llm_enrichment(summary, findings)
            if enriched_text:
                provider = enriched_provider
                llm_note = enriched_text

        return DeskBriefing(
            briefing_id=f"brf_{uuid.uuid4().hex[:10]}",
            provider=provider,
            posture=posture,
            confidence=0.88 if dom_regime != "UNKNOWN" else 0.72,
            headline=headline,
            executive_summary=summary,
            key_findings=findings,
            recommendations=recs,
            llm_note=llm_note,
        )

    def _try_llm_enrichment(self, summary: str, findings: list[str]) -> tuple[str, str]:
        """Optional read-only narrative enrichment via Gemini or OpenAI-compatible API with safe fallback."""
        prompt = (
            "You are a conservative institutional trading risk desk analyst. "
            "Do NOT propose specific entry prices or order sizes. Summarize in 2 concise sentences "
            "the key risk priority based ONLY on these verified metrics:\n"
            f"Summary: {summary}\nFindings: {' | '.join(findings[:6])}"
        )
        try:
            if self._gemini_key:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"gemini-2.0-flash:generateContent?key={self._gemini_key}"
                )
                resp = httpx.post(
                    url,
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                    timeout=8.0,
                )
                resp.raise_for_status()
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                return "gemini_enriched", str(text).strip()[:600]

            if self._llm_key:
                url = f"{self._llm_base_url.rstrip('/')}/chat/completions"
                resp = httpx.post(
                    url,
                    headers={"Authorization": f"Bearer {self._llm_key}"},
                    json={
                        "model": self._llm_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 140,
                        "temperature": 0.2,
                    },
                    timeout=8.0,
                )
                resp.raise_for_status()
                data = resp.json()
                text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                return "llm_enriched", str(text).strip()[:600]
        except Exception:
            return "deterministic_quant", ""
        return "deterministic_quant", ""
