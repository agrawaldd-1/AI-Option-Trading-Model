import hashlib
import json
import shutil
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
    if export_dir.exists():
        raise FileExistsError(f"Immutable ML export directory already exists: {export_dir}")

    export_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = export_dir.parent / f".tmp_{export_dir.name}"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    split_files: dict[str, dict[str, Any]] = {}
    checksums: list[str] = []

    try:
        for split_name, sdf in splits.items():
            tmp_p = tmp_dir / f"{split_name}.parquet"
            final_p = export_dir / f"{split_name}.parquet"
            sdf.to_parquet(tmp_p, index=False, engine="pyarrow")
            digest = sha256_file(tmp_p)
            checksums.append(f"{digest}  {split_name}.parquet")
            split_files[split_name] = {"path": str(final_p), "sha256": digest, "rows": int(len(sdf))}

        json_artifacts = {
            "feature_schema.json": feature_schema,
            "label_schema.json": label_schema,
            "dataset_manifest.json": dataset_manifest,
            "split_manifest.json": split_manifest,
            "data_quality_report.json": quality_report,
            "leakage_report.json": leakage_report,
        }
        for fname, payload in json_artifacts.items():
            p = tmp_dir / fname
            p.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
            digest = sha256_file(p)
            checksums.append(f"{digest}  {fname}")

        (tmp_dir / "checksums.sha256").write_text("\n".join(checksums) + "\n", encoding="utf-8")
        tmp_dir.rename(export_dir)
    except Exception:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    return split_files
