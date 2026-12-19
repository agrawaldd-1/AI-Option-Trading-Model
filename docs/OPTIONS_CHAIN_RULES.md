# Options Chain Rules (v1.0.0)

- **Effective-Dated Metadata:** `instrument_master_history` tracks `effective_from`/`effective_to`, `lot_size`, `tick_size`, and `is_verified`. Unverified `lot_size` (`None` in `nse_fo_eod_csv`) is never fabricated from current-day specs; calculations requiring `lot_size` are blocked.
- **Chain Coverage:** `COMPLETE` requires `>= 10` strikes, `>= 80%` CE/PE strike pairing, and both CE and PE sides; otherwise `PARTIAL` or `UNAVAILABLE`.
- **EOD Availability & Spot Overlap:** Same-day EOD OHLC, OI, settlement, PCR, Max Pain, IV, and Greeks are inaccessible before `18:00 IST` (conservative research assumption). Zero-volume `NO_TRADES` rows preserve `settlement_price` with `last_traded_price=null` and `buildup=UNKNOWN`. Spot-dependent metrics remain `null` beyond NIFTY `1d` end date (`2026-11-09`).
- **OI, PCR & Max Pain:** `PCR_OI` and `PCR_VOLUME` are computed separately with zero-denominator `null` handling. Max Pain computes aggregate call+put intrinsic payout across all candidate strikes with tie support and `PARTIAL_CHAIN_ESTIMATE` labeling when partial.
