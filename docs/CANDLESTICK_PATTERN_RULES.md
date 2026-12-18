# Candlestick Pattern Rules Reference (`v1.0.0`)

All thresholds are configurable in `configs/patterns/candlestick.yaml` and represent initial research definitions, not validated profitable trading parameters.

| Pattern | Direction | Candles | Core Geometry Rule |
| --- | --- | --- | --- |
| `HAMMER` | BULLISH | 1 | `body_ratio <= 0.35`, `lower_wick/body >= 2.0`, `upper_wick_ratio <= 0.15`, prior downtrend |
| `BULLISH_ENGULFING` | BULLISH | 2 | Bearish C1, bullish C2 engulfs C1 body, `body_ratio >= 0.45`, prior downtrend |
| `MORNING_STAR` | BULLISH | 3 | Bearish C1, small star C2 (`<= 0.30`), bullish C3 closes `>= 50%` into C1 body |
| `THREE_WHITE_SOLDIERS` | BULLISH | 3 | 3 rising bullish candles (`body_ratio >= 0.55`, `upper_wick_ratio <= 0.25`) |
| `PIERCING_LINE` | BULLISH | 2 | Bearish C1, bullish C2 penetrates `>= 50%` of C1 body |
| `BULLISH_MARUBOZU` | BULLISH | 1 | Bullish `body_ratio >= 0.85`, wicks `<= 0.08`, relative body `>= 1.1` |
| `TWEEZER_BOTTOM` | BULLISH | 2 | Matching lows within `0.15%`, C2 bullish `close_location >= 0.55` |
| `BULLISH_HARAMI` | BULLISH | 2 | Large bearish C1 (`>= 0.50`), smaller bullish C2 contained inside C1 body |
| `SHOOTING_STAR` | BEARISH | 1 | `body_ratio <= 0.35`, `upper_wick/body >= 2.0`, `lower_wick_ratio <= 0.15`, prior uptrend |
| `BEARISH_ENGULFING` | BEARISH | 2 | Bullish C1, bearish C2 engulfs C1 body, `body_ratio >= 0.45`, prior uptrend |
| `EVENING_STAR` | BEARISH | 3 | Bullish C1, small star C2 (`<= 0.30`), bearish C3 closes `<= 50%` into C1 body |
| `THREE_BLACK_CROWS` | BEARISH | 3 | 3 falling bearish candles (`body_ratio >= 0.55`, `lower_wick_ratio <= 0.25`) |
| `DARK_CLOUD_COVER` | BEARISH | 2 | Bullish C1, bearish C2 penetrates `>= 50%` into C1 body |
| `BEARISH_MARUBOZU` | BEARISH | 1 | Bearish `body_ratio >= 0.85`, wicks `<= 0.08`, relative body `>= 1.1` |
| `TWEEZER_TOP` | BEARISH | 2 | Matching highs within `0.15%`, C2 bearish `close_location <= 0.45` |
| `BEARISH_HARAMI` | BEARISH | 2 | Large bullish C1 (`>= 0.50`), smaller bearish C2 contained inside C1 body |
| `DOJI` | NEUTRAL | 1 | `body_ratio <= 0.10` |
| `DRAGONFLY_DOJI` | NEUTRAL | 1 | `body_ratio <= 0.12`, `lower_wick_ratio >= 0.65`, `upper_wick_ratio <= 0.15` |
| `GRAVESTONE_DOJI` | NEUTRAL | 1 | `body_ratio <= 0.12`, `upper_wick_ratio >= 0.65`, `lower_wick_ratio <= 0.15` |
| `SPINNING_TOP` | NEUTRAL | 1 | `0.10 <= body_ratio <= 0.35`, both wicks `>= 0.25` |
| `INSIDE_BAR` | NEUTRAL | 2 | C2 `[low, high]` strictly contained within C1 `[low, high]` |
| `OUTSIDE_BAR` | NEUTRAL | 2 | C2 `[low, high]` exceeds both ends of C1 `[low, high]` |
| `HARAMI_CROSS` | NEUTRAL | 2 | Doji (`<= 0.10`) contained inside prior substantial body (`>= 0.50`) |
