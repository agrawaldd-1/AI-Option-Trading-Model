from datetime import datetime

from app.services.events.schemas import EventRiskLevel
from app.services.volatility.base import VolatilityRegime
from app.services.volatility.configuration import VolatilityConfig
from app.services.volatility.schemas import (
    ImpliedVolatilityContext,
    RealizedVolatilityResult,
    VixAnalysisResult,
    VolatilityRegimeResult,
)


def classify_volatility_regime(
    *,
    as_of_ts: datetime,
    vix: VixAnalysisResult,
    rv: RealizedVolatilityResult,
    iv: ImpliedVolatilityContext,
    event_risk: EventRiskLevel,
    config: VolatilityConfig,
    dataset_version: str | None = None,
) -> VolatilityRegimeResult:
    """
    Deterministic, explainable volatility regime classifier using past-only rolling percentiles.
    Never forces a regime when required inputs are unavailable; never outputs confidence probabilities.
    """
    supporting: list[str] = []
    conflicting: list[str] = []
    available: list[str] = []
    missing: list[str] = []

    vix_fresh = vix.vix_value is not None and not vix.is_stale
    if vix_fresh:
        available.append("india_vix")
    else:
        missing.append("india_vix")
        if vix.is_stale and vix.vix_value is not None:
            conflicting.append("stale_india_vix_excluded")

    if vix_fresh and vix.rolling_percentile is not None:
        available.append("vix_percentile")
    else:
        missing.append("vix_percentile")

    if rv.primary_rv is not None:
        available.append("realized_volatility")
    else:
        missing.append("realized_volatility")

    if rv.rv_percentile is not None:
        available.append("rv_percentile")
    else:
        missing.append("rv_percentile")

    if iv.atm_iv is not None:
        available.append("atm_iv")
    else:
        missing.append("atm_iv")

    if event_risk != "UNKNOWN":
        available.append("event_risk")
    else:
        missing.append("event_risk")

    # Strictly exclude stale VIX percentile from regime calculation
    pct_candidates: list[float] = []
    if vix_fresh and vix.rolling_percentile is not None:
        pct_candidates.append(vix.rolling_percentile)
    if rv.rv_percentile is not None:
        pct_candidates.append(rv.rv_percentile)
    if iv.iv_percentile is not None:
        pct_candidates.append(iv.iv_percentile)

    if rv.primary_rv is None and not vix_fresh:
        return VolatilityRegimeResult(
            regime="UNAVAILABLE",
            classification_timestamp=as_of_ts,
            supporting_evidence=["core_volatility_inputs_unavailable"],
            conflicting_evidence=conflicting,
            available_features=available,
            missing_features=missing,
            reference_window_details={"lookback": config.windows.percentile_lookback},
            configuration_version=config.version,
            dataset_version=dataset_version,
            data_quality_status="UNAVAILABLE",
            confidence_probability=None,
        )

    if not pct_candidates:
        return VolatilityRegimeResult(
            regime="UNCERTAIN",
            classification_timestamp=as_of_ts,
            supporting_evidence=["insufficient_warmup_for_rolling_quantiles"],
            conflicting_evidence=conflicting,
            available_features=available,
            missing_features=missing,
            reference_window_details={"lookback": config.windows.percentile_lookback, "min_warmup": config.windows.min_warmup_observations},
            configuration_version=config.version,
            dataset_version=dataset_version,
            data_quality_status="INCOMPLETE",
            confidence_probability=None,
        )

    th = config.regime_thresholds
    avg_pct = sum(pct_candidates) / len(pct_candidates)
    spread_pct = (max(pct_candidates) - min(pct_candidates)) if len(pct_candidates) >= 2 else 0.0
    if spread_pct > th.percentile_divergence_threshold:
        conflicting.append(f"percentile_divergence={spread_pct:.1f}")

    # Event-driven volatility requires both reliable high/critical event context AND supporting vol expansion
    has_vol_expansion = bool((vix_fresh and vix.is_expanding) or rv.is_expanding or avg_pct >= th.high_percentile)
    if event_risk in ("HIGH", "CRITICAL") and has_vol_expansion:
        regime: VolatilityRegime = "EVENT_DRIVEN_VOLATILITY"
        supporting.append(f"event_risk={event_risk}")
        supporting.append(f"avg_vol_percentile={avg_pct:.1f}")
    elif avg_pct >= th.extreme_percentile:
        regime = "EXTREME_VOLATILITY"
        supporting.append(f"avg_vol_percentile={avg_pct:.1f} >= {th.extreme_percentile}")
    elif avg_pct >= th.high_percentile:
        regime = "HIGH_VOLATILITY"
        supporting.append(f"avg_vol_percentile={avg_pct:.1f} >= {th.high_percentile}")
    elif avg_pct <= th.low_percentile:
        regime = "LOW_VOLATILITY"
        supporting.append(f"avg_vol_percentile={avg_pct:.1f} <= {th.low_percentile}")
    else:
        regime = "NORMAL_VOLATILITY"
        supporting.append(f"avg_vol_percentile={avg_pct:.1f} in [{th.low_percentile}, {th.high_percentile})")

    if vix_fresh and vix.trend_state == "RISING":
        supporting.append("vix_trend=RISING")
    elif vix_fresh and vix.trend_state == "FALLING" and regime in ("HIGH_VOLATILITY", "EXTREME_VOLATILITY"):
        conflicting.append("vix_trend=FALLING_during_elevated_vol")

    dq_status = "COMPLETE" if not missing or missing == ["event_risk"] else "PARTIAL"
    return VolatilityRegimeResult(
        regime=regime,
        classification_timestamp=as_of_ts,
        supporting_evidence=supporting,
        conflicting_evidence=conflicting,
        available_features=available,
        missing_features=missing,
        reference_window_details={
            "lookback": config.windows.percentile_lookback,
            "avg_percentile": round(avg_pct, 2),
        },
        configuration_version=config.version,
        dataset_version=dataset_version,
        data_quality_status=dq_status,
        confidence_probability=None,
    )
