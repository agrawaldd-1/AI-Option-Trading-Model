import csv
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.phase3_data import DatasetInventory


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _categorize_file(path: Path) -> str:
    name = path.name.upper()
    if "OPTIONS" in name or path.parent.name == "options":
        return "options_eod"
    if name.startswith("NSEI_"):
        return "nifty_index"
    if name.startswith("INDIAVIX_"):
        return "india_vix"
    if name.startswith("NIFTY_"):
        return "sector_index"
    return "nifty_stocks"


def _audit_parquet(path: Path) -> dict[str, Any]:
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(path)
    meta = pf.metadata
    cols = pf.schema_arrow.names
    ts_col = next(
        (c for c in cols if c.lower() in ("timestamp", "datetime", "date", "trade_date", "end_time")),
        None,
    )
    earliest = None
    latest = None
    if ts_col and meta.num_rows > 0:
        col_idx = cols.index(ts_col)
        mins = []
        maxs = []
        for rg in range(meta.num_row_groups):
            stats = meta.row_group(rg).column(col_idx).statistics
            if stats is not None and stats.has_min_max:
                mins.append(stats.min)
                maxs.append(stats.max)
        if mins and maxs:
            earliest = str(min(mins))
            latest = str(max(maxs))
        else:
            table = pq.read_table(path, columns=[ts_col])
            vals = table[ts_col].to_pylist()
            earliest = str(min(vals))
            latest = str(max(vals))
    return {
        "row_count": meta.num_rows,
        "columns": cols,
        "earliest": earliest,
        "latest": latest,
    }


def _audit_csv_fast(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        row_count = 0
        earliest = None
        latest = None
        date_idx = header.index("trade_date") if "trade_date" in header else None
        for row in reader:
            row_count += 1
            if date_idx is not None and len(row) > date_idx:
                d = row[date_idx]
                if earliest is None or d < earliest:
                    earliest = d
                if latest is None or d > latest:
                    latest = d
    return {
        "row_count": row_count,
        "columns": header,
        "earliest": earliest,
        "latest": latest,
    }


def audit_all_datasets(
    db: Session,
    historical_dir: Path = Path("/data/historical"),
    options_dir: Path = Path("/data/options"),
    dataset_version: str = "v1.0",
) -> list[dict[str, Any]]:
    """Discover, checksum, audit, and persist inventory for all local CSV/Parquet datasets."""
    files: list[Path] = []
    if historical_dir.exists():
        files.extend(sorted(historical_dir.glob("*.parquet")))
    if options_dir.exists():
        files.extend(sorted(options_dir.glob("*.csv")))

    results: list[dict[str, Any]] = []
    now_utc = datetime.now(timezone.utc)

    for path in files:
        fmt = path.suffix.lstrip(".").lower()
        category = _categorize_file(path)
        checksum = _sha256_file(path)
        size_bytes = path.stat().st_size
        info = _audit_parquet(path) if fmt == "parquet" else _audit_csv_fast(path)

        stmt = (
            insert(DatasetInventory)
            .values(
                file_path=str(path),
                file_name=path.name,
                file_format=fmt,
                dataset_category=category,
                checksum_sha256=checksum,
                file_size_bytes=size_bytes,
                row_count=info["row_count"],
                columns=info["columns"],
                earliest_timestamp=info["earliest"],
                latest_timestamp=info["latest"],
                dataset_version=dataset_version,
                audited_at=now_utc,
            )
            .on_conflict_do_update(
                index_elements=["file_path"],
                set_={
                    "checksum_sha256": checksum,
                    "file_size_bytes": size_bytes,
                    "row_count": info["row_count"],
                    "columns": info["columns"],
                    "earliest_timestamp": info["earliest"],
                    "latest_timestamp": info["latest"],
                    "dataset_version": dataset_version,
                    "audited_at": now_utc,
                },
            )
        )
        db.execute(stmt)
        results.append(
            {
                "file_name": path.name,
                "category": category,
                "format": fmt,
                "row_count": info["row_count"],
                "earliest": info["earliest"],
                "latest": info["latest"],
                "checksum_sha256": checksum[:12] + "...",
            }
        )

    db.commit()
    return results
