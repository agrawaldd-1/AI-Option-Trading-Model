import csv
from pathlib import Path
from typing import Any


def profile_nse_options_csv(csv_path: Path) -> dict[str, Any]:
    """Profile the local NSE F&O daily EOD CSV without modifying source files."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Dataset not found: {csv_path}")

    total_rows = 0
    ce_rows = 0
    pe_rows = 0
    zero_volume_rows = 0
    zero_ohlc_rows = 0
    missing_oi_rows = 0
    trading_days: set[str] = set()
    expiries: set[str] = set()
    strikes: set[str] = set()

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        for row in reader:
            total_rows += 1
            trading_days.add(row["trade_date"])
            expiries.add(row["expiry_date"])
            strikes.add(row["strike_price"])

            opt_type = row["option_type"].strip().upper()
            if opt_type == "CE":
                ce_rows += 1
            elif opt_type == "PE":
                pe_rows += 1

            vol = int(float(row["volume_qty"] or 0))
            if vol == 0:
                zero_volume_rows += 1

            if (
                float(row["open"] or 0) == 0.0
                and float(row["high"] or 0) == 0.0
                and float(row["low"] or 0) == 0.0
            ):
                zero_ohlc_rows += 1

            if row["open_interest"] in ("", None):
                missing_oi_rows += 1

    sorted_days = sorted(trading_days)
    return {
        "source_file": str(csv_path.name),
        "granularity": "daily_eod_ohlc_volume_oi",
        "columns": columns,
        "total_rows": total_rows,
        "trading_days": len(trading_days),
        "earliest_date": sorted_days[0] if sorted_days else None,
        "latest_date": sorted_days[-1] if sorted_days else None,
        "unique_expiries": len(expiries),
        "unique_strikes": len(strikes),
        "ce_rows": ce_rows,
        "pe_rows": pe_rows,
        "zero_volume_rows": zero_volume_rows,
        "zero_volume_pct": round((zero_volume_rows / total_rows) * 100.0, 2) if total_rows else 0.0,
        "zero_ohl_rows": zero_ohlc_rows,
        "missing_oi_rows": missing_oi_rows,
        "intraday_candles_available": False,
        "bid_ask_available": False,
        "iv_greeks_available": False,
    }
