import argparse
import json
from pathlib import Path

from app.db.session import SessionLocal
from app.services.ml.configuration import load_ml_config
from app.services.ml.registry import import_research_artifact_bundle

DEFAULT_11B11_SHA256 = "cb12b16225ffa4172164b8ec06bff963aaf8387bb5789e4dbee5d07cc1f42483"


def main() -> None:
    parser = argparse.ArgumentParser(description="Import and register verified Phase 11B.11 Colab research candidates.")
    parser.add_argument("--zip-path", required=True)
    parser.add_argument("--expected-sha256", default=DEFAULT_11B11_SHA256)
    args = parser.parse_args()

    cfg = load_ml_config()
    db = SessionLocal()
    try:
        models = import_research_artifact_bundle(
            db=db,
            zip_path=Path(args.zip_path),
            expected_zip_sha256=args.expected_sha256,
            artifacts_root_dir=Path(cfg.resource_limits.artifacts_root_dir),
        )
        print(
            json.dumps(
                {
                    "registered_count": len(models),
                    "models": [
                        {
                            "id": m.id,
                            "model_uid": m.model_uid,
                            "approval_status": m.approval_status,
                            "artifact_checksum": m.artifact_checksum,
                        }
                        for m in models
                    ],
                },
                indent=2,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
