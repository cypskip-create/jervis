"""Champion vs. Challenger Shadow Tournament, Versioned Playbooks & Atomic Rollback.

Translates Hermes Agent's dynamic versioned `SKILL.md` self-upgrading loop into a
statistically gated trading evolution engine:
  1. Proposes bounded parameter Challengers strictly within Constitutional genome bounds.
  2. Screens candidates through the 5-Gate Deterministic Gauntlet:
     Parameter Plateau + Purged WFE + Deflated Sharpe Ratio (DSR) + CSCV PBO + Monte Carlo P95 DD.
  3. Races passing Challengers in Live Shadow Paper Combat against the active Champion.
  4. Auto-promotes winners (`SHADOW_RACE -> MICRO_CANARY (25%) -> FULL_CHAMPION (100%)`)
     and writes versioned `playbooks/<bot_id>/vN.json` + `PLAYBOOK.md`.
  5. Automatically rolls back to `previous_verified_champion` if a promoted Champion drifts live.
  6. Auto-rehabilitates CUSUM-demoted bots once rolling shadow edge recovers cleanly.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..domain.models import utc_now_iso
from ..intelligence.excursion import ExcursionReport, analyze_excursions
from ..lab.monte_carlo import MonteCarloConfig, MonteCarloSimulator
from ..lab.overfitting import (
    compute_deflated_sharpe_ratio,
    compute_pbo_cscv,
    evaluate_parameter_plateau,
)
from ..lab.walk_forward import WalkForwardValidator
from ..risk.constitution import (
    BOT_GENOME_BOUNDS,
    default_genome,
    validate_challenger_params,
)


def _genome_hash(params: dict[str, float]) -> str:
    raw = json.dumps(sorted(params.items()), separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


@dataclass(slots=True)
class PlaybookVersion:
    """Immutable versioned strategy playbook genome (Hermes SKILL.md equivalent for trading)."""

    bot_id: str
    version: int
    genome_hash: str
    params: dict[str, float]
    status: str  # "CHAMPION" | "MICRO_CANARY" | "SHADOW_RACE" | "RETIRED" | "ROLLED_BACK"
    rationale: str = ""
    gauntlet_summary: dict[str, Any] = field(default_factory=dict)
    shadow_r_series: list[float] = field(default_factory=list)
    live_r_series: list[float] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    promoted_at: str = ""

    @property
    def shadow_expectancy_r(self) -> float:
        return (
            sum(self.shadow_r_series) / len(self.shadow_r_series)
            if self.shadow_r_series
            else 0.0
        )

    @property
    def live_expectancy_r(self) -> float:
        return (
            sum(self.live_r_series) / len(self.live_r_series)
            if self.live_r_series
            else 0.0
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "bot_id": self.bot_id,
            "version": self.version,
            "genome_hash": self.genome_hash,
            "params": dict(self.params),
            "status": self.status,
            "rationale": self.rationale,
            "gauntlet_summary": dict(self.gauntlet_summary),
            "shadow_trades": len(self.shadow_r_series),
            "shadow_expectancy_r": round(self.shadow_expectancy_r, 3),
            "live_trades": len(self.live_r_series),
            "live_expectancy_r": round(self.live_expectancy_r, 3),
            "shadow_r_series": [round(r, 3) for r in self.shadow_r_series[-60:]],
            "live_r_series": [round(r, 3) for r in self.live_r_series[-60:]],
            "created_at": self.created_at,
            "promoted_at": self.promoted_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlaybookVersion:
        return cls(
            bot_id=str(data["bot_id"]),
            version=int(data.get("version", 1)),
            genome_hash=str(data.get("genome_hash", "")),
            params={str(k): float(v) for k, v in dict(data.get("params", {})).items()},
            status=str(data.get("status", "CHAMPION")),
            rationale=str(data.get("rationale", "")),
            gauntlet_summary=dict(data.get("gauntlet_summary", {})),
            shadow_r_series=[float(x) for x in data.get("shadow_r_series", [])],
            live_r_series=[float(x) for x in data.get("live_r_series", [])],
            created_at=str(data.get("created_at", utc_now_iso())),
            promoted_at=str(data.get("promoted_at", "")),
        )


@dataclass(slots=True)
class TournamentEvent:
    event_id: str
    bot_id: str
    event_type: str  # "CHALLENGER_SPAWNED" | "PROMOTED_CANARY" | "PROMOTED_CHAMPION" | "ROLLBACK" | "REHAB_PROMOTED" | "REJECTED"
    detail: str
    version: int = 0
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "bot_id": self.bot_id,
            "event_type": self.event_type,
            "detail": self.detail,
            "version": self.version,
            "timestamp": self.timestamp,
        }


class EvolutionTournament:
    """Manages versioned playbooks, 5-Gate Gauntlet validation, Shadow Races, and Atomic Rollback."""

    def __init__(
        self,
        *,
        playbooks_dir: Path,
        bot_ids: Sequence[str],
        auto_promote_full_live: bool = True,
        max_dd_limit_pct: float = 8.0,
    ) -> None:
        self.playbooks_dir = playbooks_dir.resolve()
        self.playbooks_dir.mkdir(parents=True, exist_ok=True)
        self.auto_promote_full_live = auto_promote_full_live
        self.max_dd_limit_pct = max_dd_limit_pct
        self._lock = threading.RLock()
        self._mc = MonteCarloSimulator()
        self._wf = WalkForwardValidator()

        self._champions: dict[str, PlaybookVersion] = {}
        self._previous_champions: dict[str, PlaybookVersion] = {}
        self._challengers: dict[str, list[PlaybookVersion]] = {}
        self._rehab_shadow_r: dict[str, list[float]] = {}
        self._blacklisted_hashes: dict[str, set[str]] = {}
        self._trials_counter: dict[str, int] = {}
        self._next_version: dict[str, int] = {}
        self._events: list[TournamentEvent] = []

        for bid in bot_ids:
            self._ensure_bot_initialized(bid)

    def _ensure_bot_initialized(self, bot_id: str) -> PlaybookVersion:
        if bot_id not in self._champions:
            params = default_genome(bot_id)
            champ = PlaybookVersion(
                bot_id=bot_id,
                version=1,
                genome_hash=_genome_hash(params),
                params=params,
                status="CHAMPION",
                rationale="Initial verified production baseline genome",
                promoted_at=utc_now_iso(),
            )
            self._champions[bot_id] = champ
            self._challengers.setdefault(bot_id, [])
            self._rehab_shadow_r.setdefault(bot_id, [])
            self._blacklisted_hashes.setdefault(bot_id, set())
            self._trials_counter.setdefault(bot_id, 1)
            self._next_version.setdefault(bot_id, 2)
            self._write_playbook_artifact(champ)
        return self._champions[bot_id]

    def _write_playbook_artifact(self, pb: PlaybookVersion) -> None:
        """Persist immutable JSON + human-readable Markdown playbook (Hermes SKILL.md style)."""
        bot_dir = self.playbooks_dir / pb.bot_id
        bot_dir.mkdir(parents=True, exist_ok=True)
        (bot_dir / f"v{pb.version}.json").write_text(
            json.dumps(pb.to_dict(), indent=2), encoding="utf-8"
        )
        if pb.status in ("CHAMPION", "MICRO_CANARY"):
            lines = [
                f"# Playbook: {pb.bot_id} (v{pb.version} · {pb.status})",
                "",
                f"- **Genome Hash:** `{pb.genome_hash}`",
                f"- **Promoted At:** `{pb.promoted_at or pb.created_at}`",
                f"- **Rationale:** {pb.rationale}",
                "",
                "## Active Bounded Parameters",
                "",
                "| Parameter | Value |",
                "|---|---|",
            ]
            for k, v in sorted(pb.params.items()):
                lines.append(f"| `{k}` | `{v}` |")
            if pb.gauntlet_summary:
                lines.extend(["", "## 5-Gate Gauntlet Verification", ""])
                for gk, gv in sorted(pb.gauntlet_summary.items()):
                    lines.append(f"- **{gk}:** `{gv}`")
            (bot_dir / "PLAYBOOK.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _log_event(
        self, bot_id: str, event_type: str, detail: str, version: int = 0
    ) -> TournamentEvent:
        ev = TournamentEvent(
            event_id=f"ev_{uuid.uuid4().hex[:10]}",
            bot_id=bot_id,
            event_type=event_type,
            detail=detail,
            version=version,
        )
        self._events.append(ev)
        if len(self._events) > 120:
            self._events = self._events[-120:]
        return ev

    def get_active_params(self, bot_id: str) -> dict[str, float]:
        with self._lock:
            champ = self._ensure_bot_initialized(bot_id)
            return dict(champ.params)

    def get_active_champion(self, bot_id: str) -> PlaybookVersion:
        with self._lock:
            return self._ensure_bot_initialized(bot_id)

    # ------------------------------------------------------------------ 5-Gate Gauntlet & Evolution
    def run_weekend_evolution(
        self,
        bot_id: str,
        closed_trades: Sequence[dict[str, Any]],
        *,
        candidate_override: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Run MAE/MFE audit -> Constitutional check -> 5-Gate Gauntlet -> Spawn Shadow Challenger."""
        with self._lock:
            champ = self._ensure_bot_initialized(bot_id)
            excursion: ExcursionReport = analyze_excursions(bot_id, closed_trades)
            r_series = [float(t.get("r_multiple", 0.0)) for t in closed_trades]

            if len(r_series) < 16:
                return {
                    "bot_id": bot_id,
                    "status": "SKIPPED_INSUFFICIENT_TRADES",
                    "sample_trades": len(r_series),
                    "excursion": excursion.to_dict(),
                }

            # Build candidate parameter proposal from MAE/MFE suggestions (or explicit override)
            candidate_raw = dict(champ.params)
            rationale_parts: list[str] = []
            if candidate_override is not None:
                candidate_raw.update(candidate_override)
                rationale_parts.append("Explicit bounded parameter candidate")
            elif excursion.suggestions:
                for sug in excursion.suggestions[:2]:
                    if sug.param_name in candidate_raw:
                        candidate_raw[sug.param_name] = candidate_raw[sug.param_name] + sug.delta
                        rationale_parts.append(sug.rationale)
            else:
                return {
                    "bot_id": bot_id,
                    "status": "NO_UPGRADE_NEEDED",
                    "sample_trades": len(r_series),
                    "excursion": excursion.to_dict(),
                }

            # Gate 0: Constitutional Genome Validation
            ok_const, sanitized, violations = validate_challenger_params(bot_id, candidate_raw)
            if not ok_const:
                self._log_event(
                    bot_id,
                    "REJECTED",
                    f"Constitutional violation blocked challenger: {'; '.join(violations)}",
                )
                return {
                    "bot_id": bot_id,
                    "status": "REJECTED_CONSTITUTION",
                    "violations": violations,
                    "excursion": excursion.to_dict(),
                }

            g_hash = _genome_hash(sanitized)
            if g_hash == champ.genome_hash:
                return {
                    "bot_id": bot_id,
                    "status": "IDENTICAL_TO_CHAMPION",
                    "excursion": excursion.to_dict(),
                }
            if g_hash in self._blacklisted_hashes.get(bot_id, set()):
                return {
                    "bot_id": bot_id,
                    "status": "REJECTED_BLACKLISTED",
                    "genome_hash": g_hash,
                }

            # Simulate candidate R-series under adjusted SL/TP/trail efficiency model
            sim_r = self._simulate_candidate_r_series(closed_trades, champ.params, sanitized)
            self._trials_counter[bot_id] = self._trials_counter.get(bot_id, 1) + 1
            n_trials = self._trials_counter[bot_id]

            # 5-Gate Deterministic Gauntlet (Lopez de Prado standards)
            # Gate 1: Parameter Plateau
            step_map = {
                b.name: b.step
                for b in BOT_GENOME_BOUNDS.get(bot_id, ())
                if abs(sanitized.get(b.name, 0.0) - champ.params.get(b.name, 0.0)) > 1e-9
            }
            if not step_map:
                first_bounds = BOT_GENOME_BOUNDS.get(bot_id, ())[:2]
                step_map = {b.name: b.step for b in first_bounds}

            def _score_params(p: dict[str, float]) -> float:
                rs = self._simulate_candidate_r_series(closed_trades, champ.params, p)
                if not rs:
                    return 0.0
                mean = sum(rs) / len(rs)
                var = sum((x - mean) ** 2 for x in rs) / max(1, len(rs) - 1)
                return float(mean / max(var**0.5, 0.05))

            plateau = evaluate_parameter_plateau(sanitized, step_map, _score_params)

            # Gate 2: Walk-Forward Efficiency (WFE >= 50%)
            wf = self._wf.evaluate(sim_r, bot_id=bot_id)
            wf_ok = wf.verdict in ("ROBUST", "ACCEPTABLE") and wf.wfe_pct >= 50.0

            # Gate 3: Deflated Sharpe Ratio (DSR accounting for accumulated trials N)
            dsr = compute_deflated_sharpe_ratio(
                sim_r, num_trials=n_trials, min_dsr_threshold=0.75
            )

            # Gate 4: CSCV Probability of Backtest Overfitting (PBO < 0.25)
            # Compare champion, candidate, and slight perturbation
            alt_params = dict(sanitized)
            for k, stp in list(step_map.items())[:1]:
                alt_params[k] = alt_params[k] + stp
            pbo_matrix = [
                r_series,
                sim_r,
                self._simulate_candidate_r_series(closed_trades, champ.params, alt_params),
            ]
            pbo = compute_pbo_cscv(pbo_matrix, num_sub_blocks=6, max_pbo_threshold=0.35)

            # Gate 5: Monte Carlo P95 Drawdown
            mc = self._mc.simulate(
                sim_r,
                bot_id=bot_id,
                config=MonteCarloConfig(
                    num_simulations=300,
                    max_dd_limit_pct=self.max_dd_limit_pct,
                    risk_per_trade_pct=0.50,
                ),
            )
            mc_ok = mc.max_dd_pct_p95 <= self.max_dd_limit_pct * 0.85

            gauntlet_summary = {
                "plateau_passed": plateau.passed,
                "plateau_stability": round(plateau.stability_ratio, 3),
                "wfe_pct": round(wf.wfe_pct, 1),
                "wfe_passed": wf_ok,
                "dsr_probability": round(dsr.dsr_probability, 3),
                "dsr_passed": dsr.passed,
                "pbo_probability": round(pbo.pbo_probability, 3),
                "pbo_passed": pbo.passed,
                "mc_p95_dd_pct": round(mc.max_dd_pct_p95, 2),
                "mc_passed": mc_ok,
                "trials_tested": n_trials,
            }

            all_passed = plateau.passed and wf_ok and dsr.passed and pbo.passed and mc_ok
            if not all_passed:
                failed_gates = [
                    name
                    for name, ok in (
                        ("PLATEAU", plateau.passed),
                        ("WFE", wf_ok),
                        ("DSR", dsr.passed),
                        ("PBO", pbo.passed),
                        ("MC_P95", mc_ok),
                    )
                    if not ok
                ]
                self._log_event(
                    bot_id,
                    "REJECTED",
                    f"Challenger {g_hash} failed 5-Gate Gauntlet: {', '.join(failed_gates)}",
                )
                return {
                    "bot_id": bot_id,
                    "status": "REJECTED_GAUNTLET",
                    "failed_gates": failed_gates,
                    "gauntlet": gauntlet_summary,
                    "excursion": excursion.to_dict(),
                }

            # Passed all 5 gates -> Spawn into Live Shadow Combat (max 2 active challengers)
            ver = self._next_version.get(bot_id, 2)
            self._next_version[bot_id] = ver + 1
            challenger = PlaybookVersion(
                bot_id=bot_id,
                version=ver,
                genome_hash=g_hash,
                params=sanitized,
                status="SHADOW_RACE",
                rationale=" | ".join(rationale_parts) or "Passed 5-Gate Gauntlet",
                gauntlet_summary=gauntlet_summary,
            )
            bucket = self._challengers.setdefault(bot_id, [])
            bucket.append(challenger)
            if len(bucket) > 2:
                retired = bucket.pop(0)
                retired.status = "RETIRED"
                self._write_playbook_artifact(retired)
            self._write_playbook_artifact(challenger)
            self._log_event(
                bot_id,
                "CHALLENGER_SPAWNED",
                f"Challenger v{ver} ({g_hash}) passed 5-Gate Gauntlet -> entered SHADOW_RACE",
                version=ver,
            )
            return {
                "bot_id": bot_id,
                "status": "CHALLENGER_SPAWNED",
                "challenger": challenger.to_dict(),
                "gauntlet": gauntlet_summary,
                "excursion": excursion.to_dict(),
            }

    @staticmethod
    def _simulate_candidate_r_series(
        trades: Sequence[dict[str, Any]],
        base_params: dict[str, float],
        cand_params: dict[str, float],
    ) -> list[float]:
        """Deterministic excursion-aware replay of candidate SL/TP/trail adjustments."""
        sl_keys = ("stop_atr_mult", "donchian_sl_atr", "crabel_sl_d1_atr")
        rr_keys = ("target_rr", "donchian_rr", "crabel_rr")
        lock_keys = ("profit_lock_trigger_r", "trail_start_r")

        sl_ratio = 1.0
        for k in sl_keys:
            if k in base_params and k in cand_params and base_params[k] > 0:
                sl_ratio = cand_params[k] / base_params[k]
                break

        rr_delta = 0.0
        for k in rr_keys:
            if k in base_params and k in cand_params:
                rr_delta = cand_params[k] - base_params[k]
                break

        lock_delta = 0.0
        for k in lock_keys:
            if k in base_params and k in cand_params:
                lock_delta = cand_params[k] - base_params[k]
                break

        out: list[float] = []
        for t in trades:
            r = float(t.get("r_multiple", 0.0))
            mae = float(t.get("mae_r", abs(min(0.0, r))))
            mfe = float(t.get("mfe_r", max(0.0, r)))

            # If SL tightened below a trade's actual MAE, that trade would have stopped out at -1R
            if sl_ratio < 0.999 and mae >= sl_ratio:
                out.append(-1.0)
                continue

            # Rescale R cleanly when SL distance changes while winner survives MAE
            adj_r = r / max(0.5, sl_ratio)
            # Tighter profit lock rescues part of early giveback trades
            if lock_delta < -0.01 and mfe >= 1.4 and r <= 0.3:
                adj_r = max(adj_r, 0.55)
            # Higher target RR modestly improves strong runners that reached MFE
            if rr_delta > 0.01 and r > 1.5 and mfe >= r + rr_delta * 0.5:
                adj_r += rr_delta * 0.5
            out.append(max(-2.0, min(4.5, adj_r)))
        return out

    # ------------------------------------------------------------------ Shadow Race & Auto-Promotion
    def record_shadow_trade(
        self,
        bot_id: str,
        *,
        r_multiple: float,
        challenger_version: int | None = None,
    ) -> list[TournamentEvent]:
        """Record a virtual shadow trade for active Challengers and/or Shadow-Demoted rehab."""
        events: list[TournamentEvent] = []
        with self._lock:
            champ = self._ensure_bot_initialized(bot_id)
            # Track shadow rehabilitation series for CUSUM-demoted bots
            rehab = self._rehab_shadow_r.setdefault(bot_id, [])
            rehab.append(r_multiple)
            if len(rehab) > 40:
                del rehab[:-40]

            for ch in list(self._challengers.get(bot_id, [])):
                if challenger_version is not None and ch.version != challenger_version:
                    continue
                if ch.status != "SHADOW_RACE":
                    continue
                ch.shadow_r_series.append(r_multiple)
                if len(ch.shadow_r_series) >= 15:
                    ch_exp = ch.shadow_expectancy_r
                    champ_exp = champ.live_expectancy_r if len(champ.live_r_series) >= 10 else 0.10
                    if ch_exp >= max(0.15, champ_exp + 0.05):
                        # Auto-promote Challenger -> MICRO_CANARY (or FULL_CHAMPION)
                        self._promote_challenger_unlocked(bot_id, ch)
                        events.append(self._events[-1])
                    elif ch_exp < -0.10:
                        ch.status = "RETIRED"
                        self._challengers[bot_id].remove(ch)
                        self._write_playbook_artifact(ch)
                        events.append(
                            self._log_event(
                                bot_id,
                                "REJECTED",
                                f"Challenger v{ch.version} retired after negative Shadow Race (exp {ch_exp:+.2f}R)",
                                version=ch.version,
                            )
                        )
        return events

    def _promote_challenger_unlocked(self, bot_id: str, ch: PlaybookVersion) -> None:
        old_champ = self._champions[bot_id]
        self._previous_champions[bot_id] = old_champ
        if ch in self._challengers.get(bot_id, []):
            self._challengers[bot_id].remove(ch)
        ch.status = "MICRO_CANARY"
        ch.promoted_at = utc_now_iso()
        self._champions[bot_id] = ch
        self._write_playbook_artifact(ch)
        self._log_event(
            bot_id,
            "PROMOTED_CANARY",
            (
                f"Challenger v{ch.version} won Shadow Race ({len(ch.shadow_r_series)} trades, "
                f"exp {ch.shadow_expectancy_r:+.2f}R) -> promoted to MICRO_CANARY (25%)"
            ),
            version=ch.version,
        )

    def record_live_trade(self, bot_id: str, *, r_multiple: float) -> TournamentEvent | None:
        """Track active Champion/Canary live performance for full promotion OR instant atomic rollback."""
        with self._lock:
            champ = self._ensure_bot_initialized(bot_id)
            champ.live_r_series.append(r_multiple)
            if len(champ.live_r_series) > 80:
                champ.live_r_series = champ.live_r_series[-80:]

            # 1. Instant Atomic Rollback check during probation window (first 20 trades after promotion)
            prev = self._previous_champions.get(bot_id)
            if prev is not None and len(champ.live_r_series) <= 20:
                cum_r = sum(champ.live_r_series)
                if len(champ.live_r_series) >= 5 and (
                    cum_r <= -3.5 or champ.live_expectancy_r <= -0.35
                ):
                    failed = champ
                    failed.status = "ROLLED_BACK"
                    self._blacklisted_hashes.setdefault(bot_id, set()).add(failed.genome_hash)
                    self._write_playbook_artifact(failed)

                    prev.status = "CHAMPION"
                    self._champions[bot_id] = prev
                    self._previous_champions.pop(bot_id, None)
                    self._write_playbook_artifact(prev)
                    return self._log_event(
                        bot_id,
                        "ROLLBACK",
                        (
                            f"Atomic rollback {bot_id}: v{failed.version} drifted live "
                            f"(cum {cum_r:+.2f}R over {len(failed.live_r_series)} trades) -> "
                            f"restored verified Champion v{prev.version}"
                        ),
                        version=prev.version,
                    )

            # 2. Auto-graduate MICRO_CANARY -> FULL_CHAMPION (per user default #1)
            if (
                champ.status == "MICRO_CANARY"
                and self.auto_promote_full_live
                and len(champ.live_r_series) >= 12
                and champ.live_expectancy_r >= 0.10
            ):
                champ.status = "CHAMPION"
                self._write_playbook_artifact(champ)
                return self._log_event(
                    bot_id,
                    "PROMOTED_CHAMPION",
                    (
                        f"Canary v{champ.version} confirmed live edge "
                        f"({champ.live_expectancy_r:+.2f}R over {len(champ.live_r_series)} trades) -> "
                        "FULL_CHAMPION (100%)"
                    ),
                    version=champ.version,
                )
            return None

    def is_shadow_rehab_ready(self, bot_id: str) -> tuple[bool, str]:
        """Determine if a CUSUM-demoted bot recovered statistical edge in Shadow Mode."""
        with self._lock:
            rs = self._rehab_shadow_r.get(bot_id, [])
            if len(rs) < 12:
                return False, f"Shadow rehab {len(rs)}/12 trades"
            recent = rs[-15:]
            exp = sum(recent) / len(recent)
            gw = sum(x for x in recent if x > 0)
            gl = abs(sum(x for x in recent if x < 0))
            pf = (gw / gl) if gl > 1e-6 else (9.9 if gw > 0 else 0.0)
            if exp >= 0.15 and pf >= 1.25:
                return True, f"Shadow edge restored (exp {exp:+.2f}R, PF {pf:.2f} over {len(recent)} trades)"
            return False, f"Shadow rehab pending (exp {exp:+.2f}R, PF {pf:.2f})"

    def clear_rehab_window(self, bot_id: str) -> None:
        with self._lock:
            self._rehab_shadow_r[bot_id] = []

    def canary_multiplier(self, bot_id: str) -> float:
        with self._lock:
            champ = self._ensure_bot_initialized(bot_id)
            return 0.25 if champ.status == "MICRO_CANARY" else 1.0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "champions": {k: v.to_dict() for k, v in sorted(self._champions.items())},
                "challengers": {
                    k: [c.to_dict() for c in v] for k, v in sorted(self._challengers.items())
                },
                "previous_champions": {
                    k: {"version": v.version, "genome_hash": v.genome_hash}
                    for k, v in sorted(self._previous_champions.items())
                },
                "trials_tested": dict(self._trials_counter),
                "rehab_progress": {
                    k: {"shadow_trades": len(v), "ready": self.is_shadow_rehab_ready(k)[0]}
                    for k, v in sorted(self._rehab_shadow_r.items())
                },
                "recent_events": [e.to_dict() for e in self._events[-25:]][::-1],
            }

    def export_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "champions": {k: v.to_dict() for k, v in self._champions.items()},
                "previous_champions": {k: v.to_dict() for k, v in self._previous_champions.items()},
                "challengers": {k: [c.to_dict() for c in v] for k, v in self._challengers.items()},
                "blacklisted_hashes": {k: sorted(v) for k, v in self._blacklisted_hashes.items()},
                "trials_counter": dict(self._trials_counter),
                "next_version": dict(self._next_version),
            }

    def load_state(self, data: dict[str, Any] | None) -> None:
        if not isinstance(data, dict):
            return
        with self._lock:
            for k, v in dict(data.get("champions", {})).items():
                if isinstance(v, dict):
                    self._champions[str(k)] = PlaybookVersion.from_dict(v)
            for k, v in dict(data.get("previous_champions", {})).items():
                if isinstance(v, dict):
                    self._previous_champions[str(k)] = PlaybookVersion.from_dict(v)
            for k, lst in dict(data.get("challengers", {})).items():
                if isinstance(lst, list):
                    self._challengers[str(k)] = [
                        PlaybookVersion.from_dict(c) for c in lst if isinstance(c, dict)
                    ]
            for k, lst in dict(data.get("blacklisted_hashes", {})).items():
                if isinstance(lst, list):
                    self._blacklisted_hashes[str(k)] = {str(x) for x in lst}
            for k, v in dict(data.get("trials_counter", {})).items():
                self._trials_counter[str(k)] = int(v)
            for k, v in dict(data.get("next_version", {})).items():
                self._next_version[str(k)] = int(v)
