from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def get_memory_telemetry() -> dict[str, Any]:
    """Return process RSS, peak RSS, and thread count with zero external dependencies."""
    rss_kb = 0
    hwm_kb = 0
    threads = 1
    status_path = Path("/proc/self/status")
    if status_path.exists():
        for line in status_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                rss_kb = int(line.split()[1])
            elif line.startswith("VmHWM:"):
                hwm_kb = int(line.split()[1])
            elif line.startswith("Threads:"):
                threads = int(line.split()[1])
    else:  # pragma: no cover - Windows/macOS fallback
        try:
            import resource

            hwm_kb = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
            rss_kb = hwm_kb
        except Exception:
            pass
    return {
        "pid": os.getpid(),
        "rss_mb": round(rss_kb / 1024.0, 2),
        "peak_rss_mb": round(hwm_kb / 1024.0, 2),
        "threads": threads,
    }


def get_db_storage_telemetry(db: Session) -> dict[str, Any]:
    """Return current PostgreSQL database size in MB without exposing connection strings."""
    try:
        size_bytes = db.execute(text("SELECT pg_database_size(current_database())")).scalar() or 0
        return {"db_size_mb": round(float(size_bytes) / (1024.0 * 1024.0), 2), "ok": True}
    except Exception as exc:
        return {"db_size_mb": None, "ok": False, "error": exc.__class__.__name__}
