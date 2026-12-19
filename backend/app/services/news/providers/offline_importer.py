import csv
import json
from pathlib import Path
from typing import Any


def load_offline_news_records(path: Path) -> list[dict[str, Any]]:
    """Load verified offline news records from JSON or CSV without fabricating missing fields."""
    if not path.exists():
        raise FileNotFoundError(f"Offline news dataset not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Offline news JSON must be a list of article objects.")
        return [row for row in data if isinstance(row, dict)]
    if suffix == ".csv":
        with path.open("r", encoding="utf-8", newline="") as fh:
            return [dict(row) for row in csv.DictReader(fh)]
    raise ValueError(f"Unsupported offline news format: {suffix}")
