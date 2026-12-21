import json
from pathlib import Path

import pandas as pd

from app.services.ml.meta_dataset import build_strategy_meta_dataset


def main() -> None:
    ledger_df = pd.read_parquet("/data/ml_root/ml_exports/strategy_decision_ledger_v1.0.3.parquet")
    oof_99_df = pd.read_parquet("/tmp/oof_99_baseline_binary.parquet")
    spot_dir = Path("/data/ml_root/ml_exports/dataset_v1.1.1/15m/spot_directional_737715a0")
    export_dir = Path("/data/ml_root/ml_exports/meta_dataset_v1.0.1")

    summary = build_strategy_meta_dataset(
        ledger_df=ledger_df,
        spot_dir_dir=spot_dir,
        oof_99_df=oof_99_df,
        export_dir=export_dir,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
