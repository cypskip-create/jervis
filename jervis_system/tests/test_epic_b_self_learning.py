"""Epic B tests: Constitution, FreqAI DI, Discounted Contextual Bandit, MAE/MFE, DSR/PBO/Plateau & Tournament."""

from __future__ import annotations

from pathlib import Path

from jervis_os.domain.instruments import default_instrument_registry
from jervis_os.evolution.tournament import EvolutionTournament
from jervis_os.intelligence.bandit import ContextualBanditAllocator
from jervis_os.intelligence.excursion import analyze_excursions
from jervis_os.intelligence.regime import MarketRegimeDetector, PriceBar
from jervis_os.lab.overfitting import (
    compute_deflated_sharpe_ratio,
    compute_pbo_cscv,
    evaluate_parameter_plateau,
)
from jervis_os.risk.constitution import (
    CONSTITUTION,
    clamp_risk_policy_dict,
    validate_challenger_params,
)


def test_constitutional_guardrails_block_unsafe_mutations() -> None:
    # Cannot mutate immutable safety keys
    ok, _, violations = validate_challenger_params(
        "forex_core",
        {"max_drawdown_pct": 50.0, "require_stop_loss": False, "stop_atr_mult": 2.1},
    )
    assert ok is False
    assert any("CONSTITUTION_VIOLATION" in v for v in violations)

    # Cannot push genome parameter outside bounded envelope
    ok2, _, violations2 = validate_challenger_params("forex_core", {"target_rr": 9.5})
    assert ok2 is False
    assert any("OUT_OF_BOUNDS" in v for v in violations2)

    # Valid bounded genome passes cleanly
    ok3, sanitized, violations3 = validate_challenger_params(
        "forex_core", {"stop_atr_mult": 1.9, "target_rr": 2.8}
    )
    assert ok3 is True
    assert violations3 == []
    assert sanitized["stop_atr_mult"] == 1.9
    assert sanitized["target_rr"] == 2.8

    # Risk policy clamp enforces hard ceilings
    clamped = clamp_risk_policy_dict({"max_drawdown_pct": 30.0, "require_stop_loss": False})
    assert clamped["max_drawdown_pct"] == CONSTITUTION.max_drawdown_pct_ceiling
    assert clamped["require_stop_loss"] is True


def test_freqai_dissimilarity_index_detects_extreme_ood_shock() -> None:
    reg = default_instrument_registry()
    det = MarketRegimeDetector(registry=reg)
    # Build stable in-distribution trending reference bank
    price = 1.0800
    for _ in range(45):
        bar = PriceBar(open=price, high=price + 0.0012, low=price - 0.0003, close=price + 0.0008, spread_pips=0.8)
        st = det.ingest_bar("EURUSD", bar)
        price += 0.0008
    assert st.di_status == "IN_DISTRIBUTION"
    assert st.dissimilarity_index <= 1.5

    # Inject sudden extreme out-of-distribution spread + volatility shock
    shock = PriceBar(open=price, high=price + 0.0250, low=price - 0.0200, close=price - 0.0150, spread_pips=18.0)
    st_ood = det.ingest_bar("EURUSD", shock)
    assert st_ood.dissimilarity_index > 1.5
    assert st_ood.di_status in ("CAUTION_OOD", "EXTREME_OOD")


def test_non_stationary_discounted_contextual_bandit_adapts_weights() -> None:
    bandit = ContextualBanditAllocator()
    # Bot A crushes trending regime; Bot B bleeds in trending regime
    for _ in range(12):
        bandit.record_outcome(
            bot_id="forex_core",
            regime="TRENDING_CLEAN",
            dissimilarity_index=0.4,
            r_multiple=1.8,
            slippage_pips=0.1,
        )
        bandit.record_outcome(
            bot_id="forex_scalper",
            regime="TRENDING_CLEAN",
            dissimilarity_index=0.4,
            r_multiple=-1.0,
            slippage_pips=0.4,
        )

    mults = bandit.compute_multipliers(
        {
            "forex_core": ("TRENDING_CLEAN", 0.4),
            "forex_scalper": ("TRENDING_CLEAN", 0.4),
        },
        deterministic=True,
    )
    assert mults["forex_core"] > 1.0
    assert mults["forex_scalper"] < 0.85
    assert CONSTITUTION.min_bandit_multiplier <= mults["forex_scalper"]
    assert mults["forex_core"] <= CONSTITUTION.max_bandit_multiplier


def test_excursion_mae_mfe_and_tca_suggestions() -> None:
    # Winners with tiny MAE (0.25R) and large MFE giveback (2.2R peak -> 0.5R close)
    trades = [
        {
            "position_id": f"p{i}",
            "canonical_symbol": "EURUSD",
            "r_multiple": 0.55,
            "mae_r": 0.25,
            "mfe_r": 2.20,
            "mfe_capture": 0.25,
            "slippage_pips": 0.2,
            "outcome": "WIN",
        }
        for i in range(10)
    ]
    rep = analyze_excursions("forex_core", trades)
    assert rep.winner_mae_p90 < 0.65
    assert rep.median_mfe_capture < 0.48
    suggested_params = {s.param_name for s in rep.suggestions}
    assert "stop_atr_mult" in suggested_params
    assert "profit_lock_trigger_r" in suggested_params


def test_lopez_de_prado_dsr_pbo_and_plateau_gates() -> None:
    # Strong consistent edge survives DSR even with multiple trials
    strong = [1.8, -0.7, 1.5, 1.6, -0.8, 2.0, 1.4, -0.6] * 5
    dsr_good = compute_deflated_sharpe_ratio(strong, num_trials=10, min_dsr_threshold=0.80)
    assert dsr_good.passed is True

    # Weak noisy strategy fails DSR as trials N increases
    noisy = [0.2, -0.15, 0.1, -0.2, 0.3, -0.25, 0.15, -0.1] * 5
    dsr_bad = compute_deflated_sharpe_ratio(noisy, num_trials=50, min_dsr_threshold=0.85)
    assert dsr_bad.passed is False

    # CSCV PBO: consistently superior candidate has low PBO
    weak_cand = [-0.2, 0.1, -0.3, 0.05] * 10
    med_cand = [0.4, -0.2, 0.3, -0.1] * 10
    pbo = compute_pbo_cscv([weak_cand, med_cand, strong], num_sub_blocks=6)
    assert pbo.pbo_probability < 0.25
    assert pbo.passed is True

    # Parameter plateau: smooth ridge passes, knife-edge spike fails
    smooth_rep = evaluate_parameter_plateau(
        {"x": 2.0}, {"x": 0.1}, lambda p: max(0.0, 2.0 - abs(p["x"] - 2.0))
    )
    assert smooth_rep.passed is True

    spike_rep = evaluate_parameter_plateau(
        {"x": 2.0}, {"x": 0.1}, lambda p: 2.0 if abs(p["x"] - 2.0) < 1e-6 else 0.1
    )
    assert spike_rep.passed is False


def test_champion_challenger_shadow_promotion_and_atomic_rollback(tmp_path: Path) -> None:
    tour = EvolutionTournament(
        playbooks_dir=tmp_path / "playbooks",
        bot_ids=["forex_core"],
        auto_promote_full_live=True,
    )
    # Build healthy trade set with tight winner MAE so evolution proposes tighter stop_atr_mult
    trades = [
        {
            "r_multiple": r,
            "mae_r": 0.22 if r > 0 else 1.0,
            "mfe_r": max(0.0, r) + 0.3,
            "mfe_capture": 0.78 if r > 0 else 0.0,
            "slippage_pips": 0.15,
        }
        for r in [1.9, -0.8, 1.7, 1.5, -0.7, 2.1, 1.6, -0.8] * 4
    ]
    res = tour.run_weekend_evolution("forex_core", trades)
    assert res["status"] == "CHALLENGER_SPAWNED"
    ch_ver = res["challenger"]["version"]
    assert (tmp_path / "playbooks" / "forex_core" / f"v{ch_ver}.json").exists()

    # Race Challenger in Live Shadow Mode -> wins and promotes to MICRO_CANARY (25%)
    for r in [1.6, -0.6, 1.4, 1.2, -0.5] * 3:
        tour.record_shadow_trade("forex_core", r_multiple=r)
    champ = tour.get_active_champion("forex_core")
    assert champ.version == ch_ver
    assert champ.status == "MICRO_CANARY"
    assert tour.canary_multiplier("forex_core") == 0.25

    # Induce severe live drift during probation -> INSTANT ATOMIC ROLLBACK to v1 + blacklist!
    rollback_ev = None
    for _ in range(6):
        ev = tour.record_live_trade("forex_core", r_multiple=-1.0)
        if ev is not None:
            rollback_ev = ev
    assert rollback_ev is not None
    assert rollback_ev.event_type == "ROLLBACK"
    restored = tour.get_active_champion("forex_core")
    assert restored.version == 1
    assert restored.status == "CHAMPION"
    assert (tmp_path / "playbooks" / "forex_core" / "PLAYBOOK.md").exists()
