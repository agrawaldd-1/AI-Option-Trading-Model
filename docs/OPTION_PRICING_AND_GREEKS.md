# Option Pricing, Implied Volatility & Greeks (v1.0.0)

- **Pricing Models:** European Black-Scholes-Merton (`bsm_price`) with continuous dividend yield `q=0.012` and risk-free rate `r=0.065` (explicitly labeled `VERSIONED_RESEARCH_ASSUMPTION`), plus separate `black76_price` for futures options.
- **IV Solver (`solve_implied_volatility_bsm`):** Bounded safeguarded Newton-Bisection (`[0.01, 5.00]`, tol `1e-6`, max `100` iter) using traded EOD premiums only (`last_traded_price > 0`, never zero-volume settlement). Explicitly reports `CONVERGED`, `NON_POSITIVE_TTE`, `INVALID_PREMIUM`, `OUT_OF_BOUNDS`, `MISSING_INPUTS`, or `NON_CONVERGENT`.
- **Greeks (`compute_bsm_greeks`):** Per-unit `delta`, `gamma`, `theta_annual`, `theta_per_day` (`day_count_basis=365.0`), `vega_per_unit_vol`, `vega_per_pct_vol`, and `rho_per_unit_rate`. Theoretical EOD estimates are explicitly labeled `CALCULATED_FROM_EOD` and never represented as exchange-reported values.
