from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.options_analysis import (
    ContractSelectionCandidate,
    ContractSelectionRun,
    OptionChainAnalysis,
    OptionChainSnapshot,
    OptionContractDerivedMetric,
)
from app.services.options.schemas import CanonicalOptionChainSnapshot, ContractSelectionResponse


def _dec(v: float | None) -> Decimal | None:
    return Decimal(str(round(v, 6))) if v is not None else None


class OptionsAnalysisRepository:
    """Idempotent batch persistence and point-in-time retrieval for Phase 8 options analysis."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def persist_chain_batch(
        self,
        analyzed_items: list[dict[str, Any]],
        configuration_version: str,
        dataset_version: str,
        batch_size: int = 1000,
    ) -> tuple[int, int]:
        """Persist snapshots, expiry analyses, and per-contract derived metrics idempotently."""
        if not analyzed_items:
            return 0, 0

        snap_rows = []
        for item in analyzed_items:
            snap: CanonicalOptionChainSnapshot = item["snapshot"]
            snap_rows.append(
                {
                    "snapshot_id": snap.snapshot_id,
                    "underlying": snap.underlying,
                    "trading_date": snap.trading_date,
                    "expiry": snap.expiry,
                    "operating_mode": snap.operating_mode,
                    "spot_price": _dec(snap.spot_price),
                    "spot_available_at": snap.spot_available_at,
                    "coverage_status": snap.coverage_status,
                    "ce_count": snap.ce_count,
                    "pe_count": snap.pe_count,
                    "strike_count": snap.strike_count,
                    "exchange_timestamp": snap.exchange_timestamp,
                    "available_at": snap.available_at,
                    "data_source": snap.data_source,
                    "configuration_version": configuration_version,
                    "dataset_version": dataset_version,
                    "validation_issues_json": snap.validation_issues,
                }
            )

        for i in range(0, len(snap_rows), batch_size):
            self._db.execute(
                pg_insert(OptionChainSnapshot)
                .values(snap_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_ocs_snap_ver_ds")
            )
        self._db.flush()

        snap_ids = [r["snapshot_id"] for r in snap_rows]
        id_rows = self._db.execute(
            select(OptionChainSnapshot.snapshot_id, OptionChainSnapshot.id).where(
                OptionChainSnapshot.snapshot_id.in_(snap_ids),
                OptionChainSnapshot.configuration_version == configuration_version,
                OptionChainSnapshot.dataset_version == dataset_version,
            )
        ).all()
        sid_map = {r[0]: int(r[1]) for r in id_rows}

        analysis_rows = []
        metric_rows = []
        for item in analyzed_items:
            snap = item["snapshot"]
            db_sid = sid_map.get(snap.snapshot_id)
            if db_sid is None:
                continue
            pcr = item["pcr"]
            mp = item["max_pain"]
            ivs = item["iv_surface"]
            analysis_rows.append(
                {
                    "snapshot_db_id": db_sid,
                    "underlying": snap.underlying,
                    "trading_date": snap.trading_date,
                    "expiry": snap.expiry,
                    "available_at": snap.available_at,
                    "total_call_oi": pcr["total_call_oi"],
                    "total_put_oi": pcr["total_put_oi"],
                    "total_call_volume": pcr["total_call_volume"],
                    "total_put_volume": pcr["total_put_volume"],
                    "pcr_oi": pcr["pcr_oi"],
                    "pcr_volume": pcr["pcr_volume"],
                    "near_atm_pcr_oi": pcr["near_atm_pcr_oi"],
                    "pcr_oi_change": pcr["pcr_oi_change"],
                    "max_pain_strike": _dec(mp["max_pain_strike"]),
                    "max_pain_status": mp["status"],
                    "atm_iv": ivs.get("atm_iv"),
                    "expected_move_points": ivs.get("expected_move_points"),
                    "concentration_json": item["concentration"],
                    "max_pain_curve_json": mp["payout_curve"],
                    "iv_surface_json": ivs,
                    "configuration_version": configuration_version,
                    "dataset_version": dataset_version,
                }
            )
            oi_by_id = {m.instrument_id: m for m in item["per_contract_oi"]}
            for cm in item["contract_metrics"]:
                iid = cm["instrument_id"]
                oim = oi_by_id[iid]
                metric_rows.append(
                    {
                        "snapshot_db_id": db_sid,
                        "instrument_id": iid,
                        "trading_date": snap.trading_date,
                        "expiry": snap.expiry,
                        "strike_price": _dec(cm["strike"]),
                        "option_type": cm["option_type"],
                        "available_at": snap.available_at,
                        "abs_oi_change": oim.abs_oi_change,
                        "pct_oi_change": oim.pct_oi_change,
                        "buildup_classification": oim.buildup,
                        "moneyness_region": cm["moneyness_region"],
                        "implied_volatility": cm["implied_volatility"],
                        "iv_status": cm["iv_status"],
                        "delta": cm["delta"],
                        "gamma": cm["gamma"],
                        "theta_per_day": cm["theta_per_day"],
                        "vega_per_pct": cm["vega_per_pct"],
                        "rho": cm["rho"],
                        "pricing_model": "BLACK_SCHOLES_MERTON" if cm["implied_volatility"] is not None else None,
                        "configuration_version": configuration_version,
                        "dataset_version": dataset_version,
                    }
                )

        for i in range(0, len(analysis_rows), batch_size):
            self._db.execute(
                pg_insert(OptionChainAnalysis)
                .values(analysis_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_oca_snap_ver")
            )
        for i in range(0, len(metric_rows), batch_size):
            self._db.execute(
                pg_insert(OptionContractDerivedMetric)
                .values(metric_rows[i : i + batch_size])
                .on_conflict_do_nothing(constraint="uq_ocdm_inst_date_ver_ds")
            )
        self._db.flush()
        return len(analysis_rows), len(metric_rows)

    def persist_selection_run(self, run_uid: str, resp: ContractSelectionResponse) -> int:
        run = ContractSelectionRun(
            run_uid=run_uid,
            operating_mode=resp.operating_mode,
            underlying=resp.underlying,
            requested_option_type=resp.requested_option_type,
            decision_timestamp=resp.decision_timestamp,
            snapshot_available_at=resp.snapshot_available_at,
            selection_status=resp.selection_status,
            rejection_reasons_json=resp.rejection_reasons,
            configuration_version=resp.configuration_version,
            dataset_version=resp.dataset_version,
            execution_authorized=False,
        )
        self._db.add(run)
        self._db.flush()
        for c in resp.research_candidates:
            self._db.add(
                ContractSelectionCandidate(
                    run_id=run.id,
                    instrument_id=c.instrument_id,
                    expiry=c.expiry,
                    strike_price=_dec(c.strike),
                    option_type=c.option_type,
                    eligibility_status=c.eligibility_status,
                    affordability_status=c.affordability_status,
                    research_score=c.research_score,
                    rejection_reasons_json=c.rejection_reasons,
                    supporting_evidence_json=c.supporting_evidence,
                )
            )
        self._db.commit()
        return int(run.id)
