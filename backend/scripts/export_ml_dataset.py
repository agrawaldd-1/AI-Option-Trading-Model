import argparse
import json

from app.db.session import SessionLocal
from app.services.ml.datasets.builder import build_and_export_ml_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and export Phase 11A causal ML dataset to Parquet.")
    parser.add_argument(
        "--profile",
        default="SPOT_RESEARCH_BASELINE",
        choices=[
            "SPOT_RESEARCH_BASELINE",
            "SPOT_DIRECTIONAL_ENRICHED_RESEARCH",
            "DERIVATIVES_ENRICHED_RESEARCH",
            "DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH",
        ],
    )
    parser.add_argument("--horizon", default="15m", choices=["15m", "30m", "60m"])
    parser.add_argument("--git-commit", default=None)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        ds, job = build_and_export_ml_dataset(
            db=db,
            research_profile=args.profile,
            horizon_name=args.horizon,
            git_commit=args.git_commit,
        )
        print(json.dumps({
            "dataset_id": ds.id,
            "dataset_uid": ds.dataset_uid,
            "research_profile": ds.research_profile,
            "horizon_name": ds.horizon_name,
            "total_source_rows": ds.total_source_rows,
            "accepted_rows": ds.accepted_rows,
            "rejected_rows": ds.rejected_rows,
            "feature_count": ds.feature_count,
            "content_hash": ds.content_hash,
            "export_dir": ds.export_dir,
            "duration_sec": job.duration_sec,
            "peak_memory_mb": job.peak_memory_mb,
        }, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
