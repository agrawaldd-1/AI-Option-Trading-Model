import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_ml_splits_to_parquet(
    *,
    export_dir: Path,
    splits: dict[str, pd.DataFrame],
    feature_schema: list[dict[str, Any]],
    label_schema: dict[str, Any],
    dataset_manifest: dict[str, Any],
    split_manifest: dict[str, Any],
    quality_report: dict[str, Any],
    leakage_report: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    export_dir.mkdir(parents=True, exist_ok=True)
    split_files: dict[str, dict[str, Any]] = {}
    checksums: list[str] = []

    for split_name, sdf in splits.items():
        p = export_dir / f"{split_name}.parquet"
        sdf.to_parquet(p, index=False, engine="pyarrow")
        digest = sha256_file(p)
        checksums.append(f"{digest}  {split_name}.parquet")
        split_files[split_name] = {"path": str(p), "sha256": digest, "rows": int(len(sdf))}

    json_artifacts = {
        "feature_schema.json": feature_schema,
        "label_schema.json": label_schema,
        "dataset_manifest.json": dataset_manifest,
        "split_manifest.json": split_manifest,
        "data_quality_report.json": quality_report,
        "leakage_report.json": leakage_report,
    }
    for fname, payload in json_artifacts.items():
        p = export_dir / fname
        p.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        digest = sha256_file(p)
        checksums.append(f"{digest}  {fname}")

    (export_dir / "checksums.sha256").write_text("\n".join(checksums) + "\n", encoding="utf-8")
    return split_files
