import hashlib
import resource
import time
import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.market_data.services.normalization import to_ist
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.options_analysis import OptionsComputationJob, OptionsQualityReport
from app.repositories.options_analysis import OptionsAnalysisRepository
from app.services.options.chain_builder import build_chain_snapshot, build_eod_contract
from app.services.options.configuration import OptionsAnalysisConfig, load_options_analysis_config
from app.services.options.engine import enrich_and_analyze_chain
from app.services.options.quality import audit_options_replay_quality
from app.services.options.schemas import CanonicalOptionChainSnapshot, CanonicalOptionContract


class ConcurrentOptionsJobError(Exception):
    """Raised when an identical Phase 8 replay job is already RUNNING."""


class OptionsReplayCancelled(Exception):
    """Raised when a running Phase 8 replay job is cancelled."""


def run_options_historical_replay(
    db: Session,
    underlying: str = "NIFTY",
    config: OptionsAnalysisConfig | None = None,
    max_sessions: int | None = None,
) -> OptionsComputationJob:
    """
    Bounded-memory, session-by-session historical EOD options chain replay.
    Reuses existing 1.23M PostgreSQL option records without duplicating raw OHLCV.
    Enforces overlapping NIFTY spot date coverage (never fabricates spot beyond dataset end).
    """
    cfg = config or load_options_analysis_config()
    repo = OptionsAnalysisRepository(db)

    job = OptionsComputationJob(
        batch_id=str(uuid.uuid4()),
        underlying=underlying,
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
        raise ConcurrentOptionsJobError(
            f"Options replay already RUNNING for underlying={underlying}, version={cfg.version}."
        ) from exc

    t0 = time.perf_counter()

    def _is_cancelled() -> bool:
        st = db.execute(
            select(OptionsComputationJob.job_status).where(OptionsComputationJob.id == job.id)
        ).scalar_one_or_none()
        return st == "CANCELLED"

    try:
        # 1. Load distinct trading timestamps for OPTION instruments
        ts_rows = list(
            db.execute(
                select(MarketCandle.timestamp)
                .join(Instrument, Instrument.id == MarketCandle.instrument_id)
                .where(
                    Instrument.instrument_type == "OPTION",
                    Instrument.underlying == underlying,
                    MarketCandle.timeframe == "1d",
                    MarketCandle.quality_status == "VALID",
                )
                .distinct()
                .order_by(MarketCandle.timestamp.asc())
            )
            .scalars()
            .all()
        )
        if max_sessions is not None:
            ts_rows = ts_rows[:max_sessions]

        # Content-sensitive dataset identity covering raw option observations, NIFTY spot inputs, source versions, and config hash
        h = hashlib.sha256()
        h.update(f"{underlying}:{cfg.version}:{cfg.config_hash}:{cfg.source_versions.market_data}:{cfg.source_versions.features}".encode("utf-8"))
        opt_stream = (
            select(
                MarketCandle.instrument_id,
                MarketCandle.timestamp,
                MarketCandle.close,
                MarketCandle.settlement_price,
                MarketCandle.volume,
                MarketCandle.open_interest,
            )
            .join(Instrument, Instrument.id == MarketCandle.instrument_id)
            .where(
                Instrument.instrument_type == "OPTION",
                Instrument.underlying == underlying,
                MarketCandle.timeframe == "1d",
                MarketCandle.quality_status == "VALID",
            )
            .order_by(MarketCandle.timestamp.asc(), MarketCandle.instrument_id.asc())
            .execution_options(yield_per=50000)
        )
        for r in db.execute(opt_stream):
            h.update(f"|{r[0]},{r[1].isoformat()},{r[2]},{r[3]},{r[4]},{r[5]}".encode("utf-8"))

        # 2. Load NIFTY 50 1d spot close map (actual overlapping coverage only)
        spot_rows = list(
            db.execute(
                select(MarketCandle.timestamp, MarketCandle.close)
                .join(Instrument, Instrument.id == MarketCandle.instrument_id)
                .where(
                    Instrument.symbol == "NSE:NIFTY50-INDEX",
                    MarketCandle.timeframe == "1d",
                    MarketCandle.quality_status == "VALID",
                )
                .order_by(MarketCandle.timestamp.asc())
            ).all()
        )
        for sr in spot_rows:
            h.update(f"|SPOT:{sr[0].isoformat()},{sr[1]}".encode("utf-8"))
        dataset_version = f"pg_opt_{h.hexdigest()[:12]}"
        spot_by_date: dict[date, tuple[float, datetime]] = {
            to_ist(r[0]).date(): (float(r[1]), r[0]) for r in spot_rows
        }

        prev_contracts_by_id: dict[int, CanonicalOptionContract] = {}
        prev_snap_by_expiry: dict[date, CanonicalOptionChainSnapshot] = {}
        prev_pcr_by_expiry: dict[date, float | None] = {}

        seen_snap_ids: set[str] = set()
        dup_snapshots = 0
        ts_violations = 0
        complete_chains = 0
        partial_chains = 0
        total_contracts_processed = 0
        total_snapshots = 0

        for s_idx, sess_ts in enumerate(ts_rows):
            if s_idx % 20 == 0 and _is_cancelled():
                raise OptionsReplayCancelled("Options replay cancelled during session scan.")

            t_date = to_ist(sess_ts).date()
            # Prune expired chains from previous-session cache to bound memory
            for expired_d in [d for d in prev_snap_by_expiry if d < t_date]:
                prev_snap_by_expiry.pop(expired_d, None)
                prev_pcr_by_expiry.pop(expired_d, None)
            spot_info = spot_by_date.get(t_date)
            spot_price = spot_info[0] if spot_info else None
            spot_avail = spot_info[1] if spot_info else None

            # Fetch only current session's option candles (bounded memory)
            day_rows = list(
                db.execute(
                    select(
                        Instrument.id,
                        Instrument.provider_instrument_id,
                        Instrument.expiry_date,
                        Instrument.strike_price,
                        Instrument.option_type,
                        MarketCandle.open,
                        MarketCandle.high,
                        MarketCandle.low,
                        MarketCandle.close,
                        MarketCandle.settlement_price,
                        MarketCandle.volume,
                        MarketCandle.open_interest,
                        MarketCandle.quality_status,
                        MarketCandle.tradability_status,
                        MarketCandle.source_version,
                    )
                    .join(Instrument, Instrument.id == MarketCandle.instrument_id)
                    .where(
                        Instrument.instrument_type == "OPTION",
                        Instrument.underlying == underlying,
                        MarketCandle.timeframe == "1d",
                        MarketCandle.timestamp == sess_ts,
                        MarketCandle.quality_status == "VALID",
                    )
                ).all()
            )

            by_expiry: dict[date, list[CanonicalOptionContract]] = defaultdict(list)
            curr_contracts_by_id: dict[int, CanonicalOptionContract] = {}

            for r in day_rows:
                iid = int(r[0])
                exp_d: date = r[2]
                strike_f = float(r[3])
                opt_type: str = r[4]
                prev_c = prev_contracts_by_id.get(iid)
                prev_oi = prev_c.open_interest if prev_c is not None else None
                c_obj = build_eod_contract(
                    underlying=underlying,
                    instrument_id=iid,
                    provider_instrument_id=r[1],
                    expiry=exp_d,
                    strike=strike_f,
                    option_type=opt_type,
                    exchange_timestamp=sess_ts,
                    trading_date=t_date,
                    open_p=float(r[5]),
                    high_p=float(r[6]),
                    low_p=float(r[7]),
                    close_p=float(r[8]),
                    settlement_price=float(r[9]) if r[9] is not None else None,
                    volume=int(r[10]),
                    open_interest=int(r[11]) if r[11] is not None else None,
                    quality_status=r[12],
                    tradability_status=r[13],
                    data_source=r[14] or "nse_fo_eod_csv",
                    config=cfg,
                    metadata=None,
                    dataset_version=dataset_version,
                    previous_oi=prev_oi,
                )
                by_expiry[exp_d].append(c_obj)
                curr_contracts_by_id[iid] = c_obj
                total_contracts_processed += 1

            session_analyzed: list[dict[str, Any]] = []
            for exp_d, exp_contracts in sorted(by_expiry.items()):
                snap = build_chain_snapshot(
                    contracts=exp_contracts,
                    underlying=underlying,
                    trading_date=t_date,
                    expiry=exp_d,
                    config=cfg,
                    operating_mode="HISTORICAL_EOD_RESEARCH",
                    spot_price=spot_price,
                    spot_available_at=spot_avail,
                    dataset_version=dataset_version,
                )
                analyzed = enrich_and_analyze_chain(
                    snap,
                    cfg,
                    prev_snapshot=prev_snap_by_expiry.get(exp_d),
                    prev_pcr_oi=prev_pcr_by_expiry.get(exp_d),
                )
                enriched_snap: CanonicalOptionChainSnapshot = analyzed["snapshot"]
                prev_snap_by_expiry[exp_d] = enriched_snap
                prev_pcr_by_expiry[exp_d] = analyzed["pcr"]["pcr_oi"]
                session_analyzed.append(analyzed)

                if enriched_snap.snapshot_id in seen_snap_ids:
                    dup_snapshots += 1
                else:
                    seen_snap_ids.add(enriched_snap.snapshot_id)
                if enriched_snap.available_at < enriched_snap.exchange_timestamp:
                    ts_violations += 1
                if enriched_snap.coverage_status == "COMPLETE":
                    complete_chains += 1
                elif enriched_snap.coverage_status == "PARTIAL":
                    partial_chains += 1
                total_snapshots += 1

            repo.persist_chain_batch(session_analyzed, cfg.version, dataset_version)
            prev_contracts_by_id = curr_contracts_by_id

        qual = {
            "total_snapshots": total_snapshots,
            "complete_chains": complete_chains,
            "partial_chains": partial_chains,
            "duplicate_snapshots": dup_snapshots,
            "timestamp_violations": ts_violations,
            "quality_audit_status": "PASSED" if (dup_snapshots == 0 and ts_violations == 0 and total_snapshots > 0) else "FAILED",
        }
        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        peak_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        now_utc = datetime.now(timezone.utc)

        if qual["quality_audit_status"] != "PASSED":
            db.rollback()
            db.add(OptionsQualityReport(job_id=job.id, **qual))
            persisted = db.get(OptionsComputationJob, job.id)
            if persisted:
                persisted.job_status = "FAILED"
                persisted.error_details = f"Options quality audit failed: {qual}"
                persisted.computation_duration = elapsed
                persisted.peak_memory_mb = peak_mb
                persisted.completed_at = now_utc
            db.commit()
            db.refresh(job)
            return job

        if _is_cancelled():
            raise OptionsReplayCancelled("Options replay cancelled before final commit.")

        db.add(OptionsQualityReport(job_id=job.id, **qual))
        job.processed_sessions = len(ts_rows)
        job.processed_contracts = total_contracts_processed
        job.reconstructed_snapshots = total_snapshots
        job.computation_duration = elapsed
        job.peak_memory_mb = peak_mb
        job.job_status = "COMPLETED"
        job.completed_at = now_utc
        db.commit()
        db.refresh(job)
        return job
    except OptionsReplayCancelled:
        db.rollback()
        elapsed = round(max(time.perf_counter() - t0, 1e-6), 4)
        persisted = db.get(OptionsComputationJob, job.id)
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
        persisted = db.get(OptionsComputationJob, job.id)
        if persisted:
            persisted.job_status = "FAILED"
            persisted.error_details = str(exc)
            persisted.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise
