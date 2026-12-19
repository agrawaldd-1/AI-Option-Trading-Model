from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Sequence

from app.services.market_structure.base import (
    MarketZoneRecord,
    StructureEventRecord,
    StructureSnapshotRecord,
    StructureState,
    SwingPointRecord,
    ZoneEventRecord,
)
from app.services.market_structure.configuration import MarketStructureConfig
from app.services.market_structure.fair_value_gaps import detect_fvg_at_bar
from app.services.market_structure.inducement import detect_inducement_at_bar
from app.services.market_structure.liquidity import detect_liquidity_sweeps
from app.services.market_structure.order_blocks import detect_order_blocks_at_bar
from app.services.market_structure.premium_discount import classify_premium_discount
from app.services.market_structure.rejection_blocks import detect_rejection_block_at_bar
from app.services.market_structure.structure_breaks import evaluate_structure_breaks
from app.services.market_structure.structure_state import classify_swing_label, derive_structure_state
from app.services.market_structure.supply_demand import detect_supply_demand_at_bar
from app.services.market_structure.swings import detect_causal_swing_at_bar
from app.services.market_structure.zone_lifecycle import update_zone_on_bar
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar, validate_pattern_inputs

FeatureLookupFn = Callable[[datetime], dict[str, Any] | None]


@dataclass
class MarketStructureResult:
    swings: list[SwingPointRecord] = field(default_factory=list)
    events: list[StructureEventRecord] = field(default_factory=list)
    zones: list[MarketZoneRecord] = field(default_factory=list)
    zone_events: list[ZoneEventRecord] = field(default_factory=list)
    snapshots: list[StructureSnapshotRecord] = field(default_factory=list)


def run_market_structure_engine(
    bars: Sequence[CandleBar],
    instrument: str,
    timeframe: str,
    config: MarketStructureConfig,
    feature_lookup: FeatureLookupFn | None = None,
) -> MarketStructureResult:
    """
    Chronological, strictly causal Market Structure engine covering all 17 concepts:
    Swings, HH/HL/LH/LL, EQH/EQL, BOS/CHoCH, Liquidity Sweeps, Supply/Demand,
    Order Blocks, FVGs, Premium/Discount, Inducement, and Rejection Blocks.
    """
    if not bars:
        return MarketStructureResult()
    validate_pattern_inputs(bars, timeframe)
    if timeframe not in config.supported_timeframes:
        raise ValueError(f"Unsupported timeframe for market structure: {timeframe}")

    res = MarketStructureResult()
    active_zones: list[MarketZoneRecord] = []

    last_sh: SwingPointRecord | None = None
    last_sl: SwingPointRecord | None = None
    protected_sh: SwingPointRecord | None = None
    protected_sl: SwingPointRecord | None = None
    internal_swing: SwingPointRecord | None = None
    eqh_levels: list[tuple[str, float, datetime]] = []
    eql_levels: list[tuple[str, float, datetime]] = []

    recent_high_labels: list[str] = []
    recent_low_labels: list[str] = []
    state: StructureState = "UNCERTAIN"

    for i, bar in enumerate(bars):
        if not is_valid_candle_bar(bar, timeframe):
            continue

        feats = feature_lookup(bar.candle_close_time) if feature_lookup is not None else None
        atr_val = feats.get("atr_14") if feats else None
        atr = float(atr_val) if atr_val is not None else None

        # 1. Update existing active zones on this completed candle
        still_active: list[MarketZoneRecord] = []
        for z in active_zones:
            zev = update_zone_on_bar(z, bar, i)
            if zev is not None:
                res.zone_events.append(zev)
            if z.status not in ("INVALIDATED", "EXPIRED", "FILLED"):
                still_active.append(z)
        active_zones = still_active

        # 2. Confirm eligible swings (pivot at i - right_bars, available only at bar i close)
        new_swings = detect_causal_swing_at_bar(
            bars=bars,
            bar_idx=i,
            timeframe=timeframe,
            cfg=config.swings,
            atr_at_pivot=atr,
            last_sh=last_sh,
            last_sl=last_sl,
        )
        for sw in new_swings:
            prev_same = last_sh if sw.swing_type == "SWING_HIGH" else last_sl
            lbl, lbl_ev = classify_swing_label(sw, prev_same, atr, config.swings, state)
            res.swings.append(sw)
            if lbl_ev is not None:
                res.events.append(lbl_ev)
            if sw.swing_type == "SWING_HIGH":
                internal_swing = last_sh
                last_sh = sw
                if lbl is not None:
                    recent_high_labels.append(lbl)
                    if lbl == "EQH":
                        eqh_levels.append((f"EQH:{sw.pivot_timestamp.isoformat()}", sw.price, sw.available_at))
                    if lbl == "LH":
                        sw.is_protected = True
                        protected_sh = sw
            else:
                internal_swing = last_sl
                last_sl = sw
                if lbl is not None:
                    recent_low_labels.append(lbl)
                    if lbl == "EQL":
                        eql_levels.append((f"EQL:{sw.pivot_timestamp.isoformat()}", sw.price, sw.available_at))
                    if lbl == "HL":
                        sw.is_protected = True
                        protected_sl = sw

            state = derive_structure_state(recent_high_labels[-3:], recent_low_labels[-3:], state)

        # 3. Evaluate closing-price BOS / CHoCH
        break_events, state = evaluate_structure_breaks(
            bar=bar,
            timeframe=timeframe,
            prior_state=state,
            last_sh=last_sh,
            last_sl=last_sl,
            protected_sh=protected_sh,
            protected_sl=protected_sl,
            atr=atr,
            cfg=config.structure_break,
        )
        res.events.extend(break_events)

        # 4. Build reference levels strictly available before bar.candle_close_time
        high_levels: list[tuple[str, float, datetime]] = []
        low_levels: list[tuple[str, float, datetime]] = []
        if last_sh is not None:
            high_levels.append(("SWING_HIGH", last_sh.price, last_sh.available_at))
        if last_sl is not None:
            low_levels.append(("SWING_LOW", last_sl.price, last_sl.available_at))
        high_levels.extend(eqh_levels[-5:])
        low_levels.extend(eql_levels[-5:])
        if feats:
            for k in ("pdh", "pwh", "orh_15"):
                if feats.get(k) is not None:
                    high_levels.append((k.upper(), float(feats[k]), bar.timestamp))
            for k in ("pdl", "pwl", "orl_15"):
                if feats.get(k) is not None:
                    low_levels.append((k.upper(), float(feats[k]), bar.timestamp))

        # 5. Liquidity Sweeps & Inducement
        sweeps = detect_liquidity_sweeps(
            bars=bars,
            bar_idx=i,
            timeframe=timeframe,
            prior_state=state,
            high_levels=high_levels,
            low_levels=low_levels,
            atr=atr,
            cfg=config.liquidity_sweep,
        )
        res.events.extend(sweeps)

        ind_events = detect_inducement_at_bar(
            bars=bars,
            bar_idx=i,
            timeframe=timeframe,
            prior_state=state,
            internal_swing=internal_swing,
            cfg=config.inducement,
        )
        res.events.extend(ind_events)

        # 6. Supply/Demand, Order Blocks, FVGs, and Rejection Blocks
        for z_list, zev_list in (
            detect_supply_demand_at_bar(bars, i, timeframe, atr, config.supply_demand),
            detect_order_blocks_at_bar(bars, i, timeframe, atr, break_events, config.order_block),
            detect_fvg_at_bar(bars, i, timeframe, atr, config.fair_value_gap),
            detect_rejection_block_at_bar(bar, i, timeframe, high_levels, low_levels, config.rejection_block),
        ):
            res.zones.extend(z_list)
            res.zone_events.extend(zev_list)
            active_zones.extend(z_list)

        # 7. Premium / Discount snapshot
        pd_label, r_hi, r_lo, r_mid, r_avail = classify_premium_discount(
            bar.close, last_sh, last_sl, config.premium_discount
        )
        res.snapshots.append(
            StructureSnapshotRecord(
                timestamp=bar.timestamp,
                available_at=bar.candle_close_time,
                structure_state=state,
                last_swing_high=last_sh.price if last_sh else None,
                last_swing_low=last_sl.price if last_sl else None,
                protected_high=protected_sh.price if protected_sh else None,
                protected_low=protected_sl.price if protected_sl else None,
                premium_discount_zone=pd_label,
                range_high=r_hi,
                range_low=r_lo,
                range_midpoint=r_mid,
                range_available_at=r_avail,
            )
        )

    return res
