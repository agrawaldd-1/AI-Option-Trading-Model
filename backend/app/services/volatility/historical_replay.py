import hashlib
import resource
import time
import uuid
from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.market_data.services.normalization import to_ist
from app.market_data.services.trading_calendar import list_expected_trading_days
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.options_analysis import OptionChainAnalysis, OptionChainSnapshot
from app.models.phase9_intelligence import (
    MarketContextSnapshot,
    VolatilityComputationJob,
    VolatilityQualityReport,
    VolatilityRegimeEvent,
    VolatilitySnapshot,
)
from app.services.events.schemas import EventRiskAssessment
from app.services.market_context.context_engine import fuse_market_context
from app.services.news.schemas import AggregatedNewsSentiment
from app.services.options.expiry_calendar import compute_expiry_timestamp_utc
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.volatility.configuration import VolatilityConfig, load_volatility_config
from app.services.volatility.engine import compute_volatility_series
from app.services.volatility.expected_move import classify_maturity_bucket
from app.services.volatility.quality import audit_volatility_replay_quality
from app.services.volatility.schemas import (
    ImpliedVolatilityContext,
    RealizedVolatilityResult,
    VixAnalysisResult,
    VolatilityRegimeResult,
)


class ConcurrentVolatilityJobError(Exception):
    """Raised when an identical Phase 9 volatility replay job is already RUNNING."""


class VolatilityReplayCancelled(Exception):
    """Raised when a running Phase 9 volatility replay job is cancelled."""


def _candle_close_time(ts: datetime, tf: str, source_version: str) -> datetime:
    if tf == "5m":
        return ts + timedelta(minutes=5)
    if tf == "15m":
        return ts + timedelta(minutes=15)
    if tf == "1h":
        return ts + timedelta(minutes=15 if source_version == "agg_5m_to_1h_session_end" else 60)
    return ts


def _load_instrument_bars(db: Session, symbol: str, timeframe: str) -> list[CandleBar]:
    inst = db.execute(select(Instrument).where(Instrument.symbol == symbol).limit(1)).scalar_one_or_none()
    if inst is None:
        return []
    rows = list(
        db.execute(
            select(
                MarketCandle.timestamp,
                MarketCandle.open,
                MarketCandle.high,
                MarketCandle.low,
                MarketCandle.close,
                MarketCandle.volume,
                MarketCandle.quality_status,
                MarketCandle.source_version,
            )
            .where(
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == timeframe,
                MarketCandle.quality_status == "VALID",
            )
            .order_by(MarketCandle.timestamp.asc())
        ).all()
    )
    bars: list[CandleBar] = []
    for r in rows:
        b = CandleBar(
            timestamp=r[0],
            candle_close_time=_candle_close_time(r[0], timeframe, r[7]),
            open=float(r[1]),
            high=float(r[2]),
            low=float(r[3]),
            close=float(r[4]),
            volume=int(r[5]),
            quality_status=r[6],
            source_version=r[7],
        )
        if is_valid_candle_bar(b, timeframe):
            bars.append(b)
    return bars


def run_volatility_historical_replay(
    db: Session,
    timeframe: str,
    underlying: str = "NIFTY",
    config: VolatilityConfig | None = None,
    batch_size: int = 2000,
) -> VolatilityComputationJob:
    """
    Run strictly causal Phase 9 Volatility & Market Context replay over existing NIFTY + India VIX candles,
    Phase 4 v1.0.1 features, and Phase 8.1 v1.0.1 options IV/expected move.
    """
    cfg = config or load_volatility_config()
    if timeframe not in cfg.supported_timeframes:
        raise ValueError(f"Timeframe {timeframe} not enabled in volatility config.")

    job = VolatilityComputationJob(
        batch_id=str(uuid.uuid4()),
        underlying=underlying,
        timeframe=timeframe,
        configuration_version=cfg.version,
        job_status="RUNNING",
        started_at=datetime.now(timezone.utc),
    )
    db.add(job)
    try:
        db.commit()
        db.refresh(job)
    except IntegrityError as exc:
        db.rollback()
        raise ConcurrentVolatilityJobError(
            f"Volatility replay already RUNNING for underlying={underlying}, timeframe={timeframe}."
        ) from exc

    t0 = time.perf_counter()

    def _is_cancelled() -> bool:
        st = db.execute(
            select(VolatilityComputationJob.job_status).where(VolatilityComputationJob.id == job.id)
        ).scalar_one_or_none()
        return st == "CANCELLED"

    try:
        nifty_bars = _load_instrument_bars(db, "NSE:NIFTY50-INDEX", timeframe)
        vix_bars = _load_instrument_bars(db, "NSE:INDIAVIX", timeframe)

        # Isolate Phase 8.1 v1.0.1 Options IV to a single compatible dataset_version snapshot
        opt_ds = db.execute(
            select(OptionChainAnalysis.dataset_version)
            .where(
                OptionChainAnalysis.underlying == underlying,
                OptionChainAnalysis.configuration_version == cfg.source_versions.options_analysis,
            )
            .order_by(OptionChainAnalysis.id.desc())
            .limit(1)
        ).scalar_one_or_none()

        opt_stmt = (
            select(
                OptionChainAnalysis.available_at,
                OptionChainAnalysis.trading_date,
                OptionChainAnalysis.expiry,
                OptionChainAnalysis.atm_iv,
                OptionChainAnalysis.expected_move_points,
                OptionChainAnalysis.iv_surface_json,
                OptionChainSnapshot.spot_price,
            )
            .join(OptionChainSnapshot, OptionChainSnapshot.id == OptionChainAnalysis.snapshot_db_id)
            .where(
                OptionChainAnalysis.underlying == underlying,
                OptionChainAnalysis.configuration_version == cfg.source_versions.options_analysis,
            )
            .order_by(OptionChainAnalysis.available_at.asc(), OptionChainAnalysis.expiry.asc())
        )
        if opt_ds is not None:
            opt_stmt = opt_stmt.where(OptionChainAnalysis.dataset_version == opt_ds)
        opt_rows = list(db.execute(opt_stmt).all())

        # Content-sensitive dataset identity covering full OHLC, VIX, upstream dataset_version, and config hash
        h = hashlib.sha256()
        h.update(
            f"{underlying}:{timeframe}:{cfg.version}:{cfg.config_hash}:{cfg.source_versions.features}:{cfg.source_versions.options_analysis}:{opt_ds}".encode("utf-8")
        )
        for b in nifty_bars:
            h.update(f"|N:{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close},{b.volume}".encode("utf-8"))
        for b in vix_bars:
            h.update(f"|V:{b.timestamp.isoformat()},{b.open},{b.high},{b.low},{b.close}".encode("utf-8"))
        for r in opt_rows:
            h.update(f"|O:{r[0].isoformat()},{r[2].isoformat()},{r[3]},{r[6]}".encode("utf-8"))
        dataset_version = f"pg_vol_{h.hexdigest()[:12]}"

        # Phase 4 v1.0.1 features lookup
        nifty_inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
        feat_rows = []
        if nifty_inst is not None:
            feat_rows = list(
                db.execute(
                    select(MarketFeature.available_at, MarketFeature.features_json)
                    .where(
                        MarketFeature.instrument_id == nifty_inst.id,
                        MarketFeature.timeframe == timeframe,
                        MarketFeature.feature_version == cfg.source_versions.features,
                    )
                    .order_by(MarketFeature.available_at.asc())
                ).all()
            )
        feat_avail = [r[0] for r in feat_rows]
        feat_vals = [r[1] for r in feat_rows]

        def _feat_fn(ts: datetime) -> dict[str, Any] | None:
            idx = bisect_right(feat_avail, ts) - 1
            return feat_vals[idx] if idx >= 0 else None

        by_avail: dict[datetime, list[dict[str, Any]]] = defaultdict(list)
        for r in opt_rows:
            by_avail[r[0]].append(
                {
                    "available_at": r[0],
                    "trading_date": r[1],
                    "expiry": r[2],
                    "atm_iv": r[3],
                    "expected_move_points": r[4],
                    "iv_surface": r[5],
                    "spot_price": float(r[6]) if r[6] is not None else None,
                }
            )
        opt_avail_keys = sorted(by_avail.keys())
        # Precompute running near-term ATM IV history per maturity bucket
        iv_hist_by_avail_bucket: dict[tuple[datetime, str], list[float]] = {}
        running_by_bucket: dict[str, list[float]] = defaultdict(list)
        for av in opt_avail_keys:
            unexp = [
                r
                for r in by_avail[av]
                if r["expiry"] >= r["trading_date"] and compute_expiry_timestamp_utc(r["expiry"]) > av
            ]
            for bkt in ("WEEKLY_NEAR", "WEEKLY_NEXT", "MONTHLY", "LONG"):
                iv_hist_by_avail_bucket[(av, bkt)] = list(running_by_bucket[bkt])
            if unexp:
                near = unexp[0]
                dte = (near["expiry"] - near["trading_date"]).days
                bkt = classify_maturity_bucket(dte)
                if near["atm_iv"] is not None and near["atm_iv"] > 0:
                    running_by_bucket[bkt].append(float(near["atm_iv"]))

        def _iv_fn(ts: datetime) -> tuple[list[dict[str, Any]], list[float], datetime | None, bool]:
            idx = bisect_right(opt_avail_keys, ts) - 1
            if idx < 0:
                return [], [], None, False
            av = opt_avail_keys[idx]
            as_of_date = to_ist(ts).date()
            rows = [
                r
                for r in by_avail[av]
                if r["expiry"] >= as_of_date and compute_expiry_timestamp_utc(r["expiry"]) > ts
            ]
            if not rows:
                return [], [], av, True
            t_date: date = rows[0]["trading_date"]
            is_lagged = t_date < as_of_date
            if is_lagged:
                lag_sessions = len(list_expected_trading_days(t_date + timedelta(days=1), as_of_date))
                if lag_sessions > cfg.staleness.max_eod_iv_lagged_sessions:
                    return [], [], av, True
            dte = (rows[0]["expiry"] - as_of_date).days
            bkt = classify_maturity_bucket(dte)
            return rows, iv_hist_by_avail_bucket.get((av, bkt), []), av, is_lagged

        if _is_cancelled():
            raise VolatilityReplayCancelled("Cancelled before computation.")

        snapshots, regime_events = compute_volatility_series(
            nifty_bars=nifty_bars,
            vix_bars=vix_bars,
            timeframe=timeframe,
            config=cfg,
            feature_lookup=_feat_fn,
            iv_lookup=_iv_fn,
            event_risk_lookup=None,
            dataset_version=dataset_version,
        )

        if _is_cancelled():
            raise VolatilityReplayCancelled("Cancelled after computation.")

        qual = audit_volatility_replay_quality(snapshots)
        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        peak_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        now_utc = datetime.now(timezone.utc)

        if qual["quality_audit_status"] != "PASSED":
            db.rollback()
            db.add(VolatilityQualityReport(job_id=job.id, **qual))
            persisted = db.get(VolatilityComputationJob, job.id)
            if persisted:
                persisted.job_status = "FAILED"
                persisted.error_details = f"Volatility quality audit failed: {qual}"
                persisted.computation_duration = elapsed
                persisted.peak_memory_mb = peak_mb
                persisted.completed_at = now_utc
            db.commit()
            db.refresh(job)
            return job

        snap_rows = [
            {
                **s,
                "feature_version": cfg.source_versions.features,
                "options_version": cfg.source_versions.options_analysis,
                "configuration_version": cfg.version,
                "dataset_version": dataset_version,
            }
            for s in snapshots
        ]
        for i in range(0, len(snap_rows), batch_size):
            db.execute(
                pg_insert(VolatilitySnapshot)
                .values(snap_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_vol_snap_id")
            )

        ev_rows = [
            {
                "underlying": e["underlying"],
                "timeframe": e["timeframe"],
                "timestamp": e["timestamp"],
                "available_at": e["available_at"],
                "previous_regime": e["previous_regime"],
                "new_regime": e["new_regime"],
                "supporting_evidence_json": e["supporting_evidence"],
                "conflicting_evidence_json": e["conflicting_evidence"],
                "configuration_version": cfg.version,
                "dataset_version": dataset_version,
            }
            for e in regime_events
        ]
        for i in range(0, len(ev_rows), batch_size):
            db.execute(
                pg_insert(VolatilityRegimeEvent)
                .values(ev_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_vol_reg_ev")
            )

        # Fuse and persist MarketContextSnapshots (with explicit missing-news & unknown-event statuses)
        mcs_rows = []
        for s in snapshots:
            vix_obj = VixAnalysisResult(**s["vix_json"])
            rv_obj = RealizedVolatilityResult(**s["rv_json"])
            iv_obj = ImpliedVolatilityContext(**s["iv_json"])
            reg_obj = VolatilityRegimeResult(**s["regime_json"])
            news_obj = AggregatedNewsSentiment(
                as_of=s["available_at"],
                window_minutes=60,
                feed_status="HISTORICAL_NEWS_UNAVAILABLE",
                aggregate_sentiment_label="UNKNOWN",
            )
            ev_obj = EventRiskAssessment(
                as_of=s["available_at"],
                risk_level="UNKNOWN",
                coverage_status="ECONOMIC_EVENT_COVERAGE_UNKNOWN",
            )
            ctx = fuse_market_context(
                underlying=underlying,
                timeframe=timeframe,
                as_of=s["available_at"],
                vix=vix_obj,
                rv=rv_obj,
                iv=iv_obj,
                regime=reg_obj,
                news=news_obj,
                event_risk=ev_obj,
                configuration_version=cfg.version,
                dataset_version=dataset_version,
            )
            mcs_rows.append(
                {
                    "underlying": ctx.underlying,
                    "timeframe": ctx.timeframe,
                    "as_of": ctx.as_of,
                    "volatility_regime": ctx.volatility_regime,
                    "vix_value": ctx.vix_value,
                    "vix_trend": ctx.vix_trend,
                    "realized_volatility": ctx.realized_volatility,
                    "atm_iv": ctx.atm_iv,
                    "iv_percentile": ctx.iv_percentile,
                    "iv_rv_ratio": ctx.iv_rv_ratio,
                    "expected_move_points": ctx.expected_move_points,
                    "news_sentiment": ctx.news_sentiment,
                    "event_risk": ctx.event_risk,
                    "data_quality": ctx.data_quality,
                    "freshness_metadata_json": ctx.freshness_metadata,
                    "evidence_json": ctx.evidence,
                    "unavailable_features_json": ctx.unavailable_features,
                    "configuration_version": ctx.configuration_version,
                    "dataset_version": dataset_version,
                    "confidence_probability": None,
                    "execution_authorized": False,
                }
            )
        for i in range(0, len(mcs_rows), batch_size):
            db.execute(
                pg_insert(MarketContextSnapshot)
                .values(mcs_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_mcs_id")
            )

        if _is_cancelled():
            raise VolatilityReplayCancelled("Cancelled before final commit.")

        db.add(VolatilityQualityReport(job_id=job.id, **qual))
        job.processed_bars = len(nifty_bars)
        job.snapshots_count = len(snap_rows)
        job.regime_events_count = len(ev_rows)
        job.computation_duration = elapsed
        job.peak_memory_mb = peak_mb
        job.job_status = "COMPLETED"
        job.completed_at = now_utc
        db.commit()
        db.refresh(job)
        return job
    except VolatilityReplayCancelled:
        db.rollback()
        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        persisted = db.get(VolatilityComputationJob, job.id)
        if persisted:
            persisted.job_status = "CANCELLED"
            persisted.computation_duration = elapsed
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(persisted)
            return persisted
        return job
    except Exception as exc:
        db.rollback()
        persisted = db.get(VolatilityComputationJob, job.id)
        if persisted:
            persisted.job_status = "FAILED"
            persisted.error_details = str(exc)
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
