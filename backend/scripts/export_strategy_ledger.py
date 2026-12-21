import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.strategies import StrategyDecisionLedger


def export_strategy_ledger(
    *,
    research_profile: str = "SPOT_RESEARCH_BASELINE",
    strategy_version: str = "1.0.3",
    output_path: Path = Path("/data/ml_root/ml_exports/strategy_decision_ledger_v1.0.3.parquet"),
) -> dict:
    db = SessionLocal()
    try:
        rows = list(
            db.execute(
                select(
                    StrategyDecisionLedger.decision_timestamp,
                    StrategyDecisionLedger.available_at,
                    StrategyDecisionLedger.underlying,
                    StrategyDecisionLedger.timeframe,
                    StrategyDecisionLedger.research_profile,
                    StrategyDecisionLedger.strategy_version,
                    StrategyDecisionLedger.dataset_version,
                    StrategyDecisionLedger.decision,
                    StrategyDecisionLedger.strategy_name,
                    StrategyDecisionLedger.source_episode_key,
                    StrategyDecisionLedger.daily_trend,
                    StrategyDecisionLedger.htf_bias,
                    StrategyDecisionLedger.volatility_regime,
                    StrategyDecisionLedger.execution_authorized,
                )
                .where(
                    StrategyDecisionLedger.research_profile == research_profile,
                    StrategyDecisionLedger.strategy_version == strategy_version,
                )
                .order_by(StrategyDecisionLedger.decision_timestamp.asc())
            ).all()
        )
        if not rows:
            raise RuntimeError(f"No StrategyDecisionLedger rows found for {research_profile} v{strategy_version}")

        df = pd.DataFrame(
            rows,
            columns=[
                "decision_timestamp",
                "available_at",
                "underlying",
                "timeframe",
                "research_profile",
                "strategy_version",
                "dataset_version",
                "decision",
                "strategy_name",
                "source_episode_key",
                "daily_trend",
                "htf_bias",
                "volatility_regime",
                "execution_authorized",
            ],
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(output_path, index=False)
        sha = hashlib.sha256(output_path.read_bytes()).hexdigest()
        meta = {
            "output_path": str(output_path),
            "sha256": sha,
            "row_count": int(len(df)),
            "research_profile": research_profile,
            "strategy_version": strategy_version,
            "dataset_versions": sorted(df["dataset_version"].unique().tolist()),
            "decision_counts": {str(k): int(v) for k, v in df["decision"].value_counts().to_dict().items()},
            "start_timestamp": df["decision_timestamp"].min().isoformat(),
            "end_timestamp": df["decision_timestamp"].max().isoformat(),
        }
        output_path.with_suffix(".manifest.json").write_text(json.dumps(meta, indent=2))
        return meta
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Phase 10.3 strategy decision ledger from PostgreSQL.")
    parser.add_argument("--profile", default="SPOT_RESEARCH_BASELINE")
    parser.add_argument("--strategy-version", default="1.0.3")
    parser.add_argument("--output", default="/data/ml_root/ml_exports/strategy_decision_ledger_v1.0.3.parquet")
    args = parser.parse_args()
    meta = export_strategy_ledger(
        research_profile=args.profile,
        strategy_version=args.strategy_version,
        output_path=Path(args.output),
    )
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
