from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.options_analysis import OptionQuote
from app.services.live_data.gap_recovery import get_gap_summary
from app.services.live_data.normalization import normalize_live_event_timestamps


def get_live_data_quality_summary(db: Session) -> dict[str, Any]:
    genuine_quotes_count = int(
        db.execute(
            select(func.count(OptionQuote.id)).where(
                OptionQuote.bid_price.is_not(None),
                OptionQuote.ask_price.is_not(None),
                OptionQuote.bid_price > 0,
                OptionQuote.ask_price >= OptionQuote.bid_price,
            )
        ).scalar_one()
    )
    gaps = get_gap_summary(db)
    return {
        "genuine_intraday_quotes_count": genuine_quotes_count,
        "gaps": gaps,
    }


__all__ = ["get_live_data_quality_summary", "normalize_live_event_timestamps"]
